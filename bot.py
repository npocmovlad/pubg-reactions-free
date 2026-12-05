import argparse
import gzip
from html import escape
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen

import clips

ROOT = Path(__file__).resolve().parent
HEARTBEAT = Path("/tmp/pubg-bot-heartbeat")
PUBG = "https://api.pubg.com/shards/steam"


class ServiceError(Exception):
    def __init__(self, service, detail, status=None):
        super().__init__(f"{service} — {detail}")
        self.status = status


def request_json(service, url, headers=None, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept-Encoding": "gzip", **(headers or {})}
    if data is not None:
        headers["Content-Type"] = "application/json"
    try:
        with urlopen(Request(url, data=data, headers=headers), timeout=40) as response:
            body = response.read()
            if response.headers.get("Content-Encoding", "").lower() == "gzip":
                body = gzip.decompress(body)
            return json.loads(body)
    except HTTPError as error:
        raise ServiceError(service, f"HTTP {error.code}", error.code) from None
    except (URLError, OSError, ValueError):
        raise ServiceError(service, "помилка з’єднання або формату відповіді") from None


def telegram(config, method, **payload):
    result = request_json(
        "Telegram", f"https://api.telegram.org/bot{config['telegram_token']}/{method}",
        payload=payload,
    )
    if not result["ok"]:
        raise ServiceError("Telegram", "запит відхилено")
    return result["result"]


def load_config():
    config_path = ROOT / "config.json"
    config = {"pubg_name": "SHOOOOOOOO-"}
    if config_path.is_file():
        with config_path.open(encoding="utf-8-sig") as handle:
            config.update(json.load(handle))
    for key, variable in {
        "telegram_token": "TELEGRAM_BOT_TOKEN",
        "pubg_api_key": "PUBG_API_KEY",
        "channel": "TELEGRAM_CHANNEL",
        "pubg_name": "PUBG_NAME",
    }.items():
        if variable in os.environ:
            config[key] = os.environ[variable].strip()
    for key in ("telegram_token", "pubg_api_key", "channel"):
        if not str(config.get(key, "")).strip() or str(config[key]).startswith("ВСТАВ"):
            raise ValueError(f"Заповни поле {key} у config.json")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", config["telegram_token"]):
        raise ValueError("Перевір telegram_token у config.json")
    if not re.fullmatch(r"(?:@[A-Za-z0-9_]+|-100[0-9]+)", str(config["channel"])):
        raise ValueError("Вкажи @назва_каналу або числовий ID каналу")
    return config


def player_info(config):
    query = urlencode({"filter[playerNames]": config["pubg_name"]})
    try:
        response = request_json(
            "PUBG (пошук гравця)", f"{PUBG}/players?{query}",
            {"Accept": "application/vnd.api+json", "Authorization": f"Bearer {config['pubg_api_key']}"},
        )
    except ServiceError as error:
        if error.status != 404:
            raise
        raise ValueError(f"PUBG не знайшов нік {config['pubg_name']} у Steam") from None
    if not response["data"]:
        raise ValueError(f"PUBG не знайшов нік {config['pubg_name']} у Steam")
    player = response["data"][0]
    matches = player["relationships"]["matches"]["data"]
    return player["id"], [match["id"] for match in matches]


def report_kills(account_id, player_name):
    path = quote(account_id, safe="")
    streams = request_json(
        "PUBG Report", f"https://api.pubg.report/v1/players/{path}/streams",
        {"Accept": "application/json", "User-Agent": "PUBG-Kill-Bot/1.0"},
    )
    if streams is None:
        return []
    if not isinstance(streams, dict) or any(not isinstance(group, list) for group in streams.values()):
        raise ServiceError("PUBG Report", "несподіваний формат реакцій")

    kills = []
    for group in streams.values():
        for event in group:
            if not isinstance(event, dict) or event.get("Event") not in ("LogPlayerKill", "LogPlayerKillV2", "LogPlayerDeath"):
                continue
            killer, victim = event.get("Killer"), event.get("Victim")
            if not isinstance(killer, str) or not killer:
                continue
            if not isinstance(victim, str) or not victim or victim.casefold() == killer.casefold():
                continue
            if player_name.casefold() not in (killer.casefold(), victim.casefold()):
                continue
            match = event.get("MatchID")
            attack = str(event.get("AttackID", ""))
            video = str(event.get("VideoID", "")).removeprefix("v")
            if not isinstance(match, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", match):
                continue
            if not attack.isascii() or not attack.isdigit() or not re.fullmatch(r"[0-9]+", video):
                continue
            key = f"{match}/{attack}/{victim.casefold()}"
            link = f"https://www.twitch.tv/videos/{video}"
            offset = re.fullmatch(r"([0-9]+):([0-5]?[0-9]):([0-5]?[0-9])",
                                  str(event.get("TimeDiff", "")))
            if offset:
                hours, minutes, seconds = map(int, offset.groups())
                link += f"?t={hours}h{minutes}m{seconds}s"
            kills.append((str(event.get("TimeEvent", "")), key, victim, link))
    return sorted(kills)


def open_state():
    mount = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    if os.environ.get("RAILWAY_PROJECT_ID") and not mount:
        raise ValueError("У Railway підключи Volume до сервісу за шляхом /data")
    db = sqlite3.connect((Path(mount) if mount else ROOT) / "history.sqlite3")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS initialized (scope TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS matches (
            scope TEXT, id TEXT, PRIMARY KEY (scope, id)
        );
        CREATE TABLE IF NOT EXISTS posts (
            id INTEGER PRIMARY KEY, scope TEXT, match_id TEXT, body TEXT,
            telegram_message_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS clip_candidates (
            post_id INTEGER PRIMARY KEY, victim TEXT NOT NULL, event_time TEXT NOT NULL
        );
    """)
    return db


def post_markup(body):
    lines = body.splitlines()
    matchup = lines[1] if len(lines) > 1 else ""
    if " → " not in matchup:
        return {"text": body}
    player, victim = matchup.split(" → ", 1)
    buttons = []
    for line in lines[2:]:
        match = re.fullmatch(
            r"▶️ (?:Twitch: |PUBG Clips: )?(https://\S+)", line.strip()
        )
        if not match:
            continue
        url = match[1]
        host = urlsplit(url).hostname
        label = {
            "www.twitch.tv": "▶️ Дивитися на Twitch",
            "pubgclips.com": "🎞 PUBG Clips",
            "pubg.report": "▶️ Дивитися запис",
        }.get(host)
        if label:
            buttons.append([{"text": label, "url": url}])
    heading = "💀 СМЕРТЬ У PUBG" if lines[0].startswith("💀") else "🎬 КІЛ У PUBG"
    twitch_url = next((row[0]["url"] for row in buttons
                       if urlsplit(row[0]["url"]).hostname == "www.twitch.tv"), None)
    preview_url = twitch_url or next((row[0]["url"] for row in buttons
                                      if urlsplit(row[0]["url"]).hostname == "pubgclips.com"), None)
    watch_links = "\n".join(
        '<a href="{}">{}</a>'.format(escape(button["url"]), escape(button["text"]))
        for (button,) in buttons
    )
    return {
        "text": (
            f"{heading}\n\n"
            f"🎯 <b>{escape(player)}</b> → <b>{escape(victim)}</b>"
            + (f"\n\n{watch_links}" if watch_links else "")
        ),
        "parse_mode": "HTML",
        "link_preview_options": (
            {"url": preview_url, "prefer_large_media": True, "show_above_text": True}
            if preview_url else {"is_disabled": True}
        ),
        **({"reply_markup": {"inline_keyboard": buttons}} if buttons else {}),
    }


def publish_pending(db, config, scope):
    for post_id, body in db.execute(
        "SELECT id, body FROM posts WHERE scope = ? AND telegram_message_id IS NULL ORDER BY id",
        (scope,),
    ).fetchall():
        markup = post_markup(body)
        preview = markup.get("link_preview_options", {}).get("url", "")
        if urlsplit(preview).hostname not in {"www.twitch.tv", "pubgclips.com"}:
            continue
        message = telegram(config, "sendMessage", chat_id=config["channel"], **markup)
        with db:
            db.execute(
                "UPDATE posts SET telegram_message_id = ? WHERE id = ?",
                (message["message_id"], post_id),
            )
        print(f"Опубліковано пост {message['message_id']}", flush=True)


def match_events(match_id, account, player_name):
    headers = {"Accept": "application/vnd.api+json"}
    match = request_json("PUBG (матч)", f"{PUBG}/matches/{quote(match_id, safe='')}", headers)
    assets = {asset["id"] for asset in match["data"]["relationships"]["assets"]["data"]}
    url = next(
        (item["attributes"]["URL"] for item in match["included"]
         if item["type"] == "asset" and item["id"] in assets),
        None,
    )
    if not url:
        raise ServiceError("PUBG", f"немає телеметрії для матчу {match_id}")
    events = request_json("PUBG (телеметрія)", url, headers)
    if not isinstance(events, list):
        raise ServiceError("PUBG", "несподіваний формат телеметрії")
    for index, event in enumerate(events):
        if event.get("_T") not in ("LogPlayerKill", "LogPlayerKillV2"):
            continue
        killer = event.get("killer") or {}
        victim = event.get("victim") or {}
        death = victim.get("accountId") == account
        if not death and killer.get("accountId") != account:
            continue
        attacker = killer.get("name") or ("Самогубство" if event.get("isSuicide") else "Причина невідома")
        target = player_name if death else victim.get("name") or "Невідомий гравець"
        heading = "💀 Смерть у PUBG" if death else "🎬 Кіл у PUBG"
        key = f"{match_id}/{event.get('attackId', '')}/{target.casefold()}"
        yield index, key, f"{heading}\n{attacker} → {target}", attacker if death else target, event.get("_D")


def poll(db, config, channel_id, account, match_ids):
    scope = f"pubg-matches/{channel_id}/{account}"
    report_scope = f"pubg-report/{channel_id}/{account}"
    initialized = db.execute(
        "SELECT 1 FROM initialized WHERE scope = ?", (scope,),
    ).fetchone()
    if not initialized and match_ids:
        with db:
            db.executemany("INSERT OR IGNORE INTO matches VALUES (?, ?)",
                           ((scope, match_id) for match_id in match_ids))
            db.execute("INSERT INTO initialized VALUES (?)", (scope,))
        print("PUBG підключено. Відстежую кіли та смерті в нових матчах.", flush=True)
        return scope, []

    try:
        reactions = report_kills(account, config["pubg_name"])
    except ServiceError as error:
        print(f"{error}. Події PUBG залишаться в черзі до появи запису.", flush=True)
        reactions = []
    links = {key: link for _, key, _, link in reactions}
    for match_id in reversed(match_ids):
        if db.execute("SELECT 1 FROM matches WHERE scope = ? AND id = ?",
                      (scope, match_id)).fetchone():
            continue
        try:
            events = list(match_events(match_id, account, config["pubg_name"]))
        except ServiceError as error:
            print(f"{error}. Матч {match_id} буде перевірено повторно.", flush=True)
            continue
        with db:
            for index, key, body, opponent, event_time in events:
                if key in links:
                    body += f"\n\n▶️ Twitch: {links[key]}"
                post = db.execute(
                    "INSERT INTO posts (scope, match_id, body) VALUES (?, ?, ?)",
                    (scope, f"{key}/{index}", body),
                )
                if event_time:
                    db.execute("INSERT INTO clip_candidates VALUES (?, ?, ?)",
                               (post.lastrowid, opponent, event_time))
            db.execute("INSERT INTO matches VALUES (?, ?)", (scope, match_id))

    for _, key, _, link in reactions:
        for post_id, body, message_id in db.execute(
            "SELECT id, body, telegram_message_id FROM posts "
            "WHERE scope = ? AND substr(match_id, 1, ?) = ?",
            (scope, len(key) + 1, f"{key}/"),
        ).fetchall():
            if "▶️ Twitch:" in body:
                continue
            updated = f"{body}\n\n▶️ Twitch: {link}"
            if message_id is not None:
                try:
                    telegram(config, "editMessageText", chat_id=config["channel"],
                             message_id=message_id, **post_markup(updated))
                except ServiceError as error:
                    print(f"Не вдалося додати Twitch до поста {message_id}: {error}", flush=True)
                    continue
            with db:
                db.execute("UPDATE posts SET body = ? WHERE id = ?", (updated, post_id))
    publish_pending(db, config, report_scope)
    publish_pending(db, config, scope)
    return scope, [reaction for reaction in reactions
                          if reaction[2].casefold() != config["pubg_name"].casefold()]


def add_clips_links(db, config, scope, kills, account):
    try:
        reactions = clips.read_reactions(account)
    except Exception as error:
        print(f"PUBG Clips — сторінку не вдалося прочитати ({type(error).__name__}).", flush=True)
        return False
    print(f"PUBG Clips — знайдено кілів на першій сторінці: {len(reactions)}.", flush=True)
    candidates = db.execute(
        "SELECT p.id, p.body, p.telegram_message_id, c.victim, c.event_time "
        "FROM clip_candidates c JOIN posts p ON p.id = c.post_id "
        "WHERE p.scope = ? AND instr(p.body, ?) = 0",
        (scope, clips.ORIGIN),
    ).fetchall()
    legacy_scope = scope.replace("pubg-matches/", "pubg-report/", 1)
    for event_time, key, victim, _ in kills:
        post = db.execute(
            "SELECT id, body, telegram_message_id FROM posts "
            "WHERE scope = ? AND match_id = ? AND telegram_message_id IS NOT NULL",
            (legacy_scope, key),
        ).fetchone()
        if post and clips.ORIGIN not in post[1]:
            candidates.append((*post, victim, event_time))

    for post_id, body, message_id, victim, event_time in candidates:
        death = body.startswith("💀")
        link = clips.unique_link(reactions, victim, event_time, death=death)
        if not link:
            continue
        updated = f"{body}\n▶️ PUBG Clips: {link}"
        if message_id is not None:
            try:
                telegram(config, "editMessageText", chat_id=config["channel"],
                         message_id=message_id, **post_markup(updated))
            except ServiceError as error:
                print(f"PUBG Clips — не вдалося оновити пост {message_id}: {error}", flush=True)
                continue
        with db:
            db.execute("UPDATE posts SET body = ? WHERE id = ?", (updated, post_id))
        print(f"PUBG Clips — додано посилання до поста {message_id}.", flush=True)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="одна перевірка для планувальника")
    parser.add_argument("--test", action="store_true", help="надіслати тест у канал")
    args = parser.parse_args()
    config = load_config()
    bot = telegram(config, "getMe")
    channel = telegram(config, "getChat", chat_id=config["channel"])
    if channel["type"] != "channel":
        raise ValueError("Вкажи Telegram-канал у полі channel")
    member = telegram(config, "getChatMember", chat_id=channel["id"], user_id=bot["id"])
    if member["status"] != "administrator" or not member.get("can_post_messages"):
        raise ValueError("Додай бота до адміністраторів каналу і дозволь публікацію")
    config["channel"] = channel["id"]
    if args.test:
        player_info(config)
        telegram(config, "sendMessage", chat_id=channel["id"], text="✅ PUBG-бот підключено до каналу.")
        print("Тестовий пост надіслано.")
        return

    print(f"Канал: {channel['title']} | PUBG: {config['pubg_name']}", flush=True)
    with closing(open_state()) as db:
        next_clips_check = 0
        account = None
        while True:
            try:
                # Keep source checks and delivery running during PUBG API outages.
                try:
                    account, match_ids = player_info(config)
                except (ServiceError, ValueError) as error:
                    if account is None:
                        saved = db.execute(
                            "SELECT scope FROM initialized WHERE scope LIKE ? ORDER BY rowid DESC LIMIT 1",
                            (f"pubg-matches/{channel['id']}/%",),
                        ).fetchone()
                        if saved:
                            account = saved[0].rsplit("/", 1)[-1]
                    if account is None:
                        raise
                    match_ids = []
                    print(f"{error}. Перевіряю записи для збереженого акаунта.", flush=True)
                scope, kills = poll(db, config, channel["id"], account, match_ids)
                clips_ok = True
                if time.monotonic() >= next_clips_check:
                    clips_ok = add_clips_links(db, config, scope, kills, account)
                    next_clips_check = time.monotonic() + 120
                publish_pending(db, config, scope)
                if args.once and not clips_ok:
                    raise ServiceError("PUBG Clips", "перевірка не завершилась; повтор за розкладом")
                print("Перевірку завершено." if args.once else "Перевірку завершено. Наступна через 2 хвилини.", flush=True)
            except ServiceError as error:
                if args.once:
                    raise
                print(f"{error}. Повторю перевірку через 2 хвилини.", flush=True)
            except Exception:
                if args.once:
                    raise
                import traceback
                traceback.print_exc()
                print("Збій перевірки. Повторю через 2 хвилини.", flush=True)
            HEARTBEAT.touch()
            if args.once:
                return
            time.sleep(120)


if __name__ == "__main__":
    while True:
        try:
            main()
            break
        except KeyboardInterrupt:
            print("\\nБота зупинено.")
            break
        except Exception:
            import traceback
            traceback.print_exc()
            if "--once" in __import__("sys").argv:
                raise SystemExit(1)
            print("Помилка запуску. Автоматично повторю через 30 секунд.", flush=True)
            HEARTBEAT.touch()
            time.sleep(30)

