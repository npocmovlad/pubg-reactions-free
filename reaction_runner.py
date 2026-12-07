"""One scheduled source check. No official PUBG match API is required."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import os
import subprocess
import time

from bot import telegram, post_markup
import dedup
import reaction_sources

ACCOUNT = "account.95b4b416d817432096df3d239eef1c69"
NAME = "SHOOOOOOOO-"
STATE = Path("state/seen.json")


def hashes(reaction, key):
    result = set()
    for link in reaction.links.values():
        result.update(dedup.event_hashes(ACCOUNT, reaction.opponent, reaction.time, reaction.death, link, key, reaction.match_key))
    return result


def collect():
    events, failures = [], []
    for label, reader, args in (("Report", reaction_sources.report, (ACCOUNT, NAME)), ("Clips", reaction_sources.clips, (ACCOUNT,))):
        try:
            values = reader(*args)
            print(f"{label}: {len(values)} reactions", flush=True)
            events.extend(values)
        except Exception as error:
            # Avoid printing request objects or credentials in public workflow logs.
            print(f"{label}: failed ({type(error).__name__}); retry on next scheduled run", flush=True)
            failures.append(label)
    return sorted(events, key=lambda r: r.time), failures


def persist(seen, remote):
    dedup.save(STATE, seen)
    if not remote:
        return
    subprocess.run(["git", "add", str(STATE)], check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        return
    subprocess.run(["git", "commit", "-m", "Save opaque reaction fingerprints [skip ci]"], check=True)
    for attempt in range(3):
        if subprocess.run(["git", "push", "origin", "HEAD:main"]).returncode == 0:
            return
        if attempt < 2:
            time.sleep(2)
            subprocess.run(["git", "pull", "--rebase", "origin", "main"], check=True)
    raise RuntimeError("Could not save delivery state; stopping before another publication")


def deliver(events, seen, key, config, checkpoint):
    sent = skipped = 0
    for reaction in events:
        identifiers = hashes(reaction, key)
        if identifiers & seen:
            # Also retain a newly discovered second source for this same event.
            seen.update(identifiers)
            skipped += 1
            continue
        player, victim = (reaction.opponent, NAME) if reaction.death else (NAME, reaction.opponent)
        heading = "💀 Смерть у PUBG" if reaction.death else "🎬 Кіл у PUBG"
        body = f"{heading}\n{player} → {victim}"
        for label, url in sorted(reaction.links.items(), key=lambda item: item[0] != "Twitch"):
            body += f"\n▶️ {label}: {url}"
        message = telegram(config, "sendMessage", chat_id=config["channel"], **post_markup(body))
        seen.update(identifiers)
        checkpoint(seen)
        sent += 1
        print(f"Published message {message['message_id']}", flush=True)
        time.sleep(1)
    checkpoint(seen)
    return sent, skipped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--remote-state", action="store_true")
    args = parser.parse_args()
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    key = os.environ.get("DEDUP_KEY", token)
    seen = dedup.load(STATE)
    events, failures = collect()
    config = {"telegram_token": token, "channel": os.environ.get("TELEGRAM_CHANNEL", "@shooookills")}
    me = telegram(config, "getMe")
    channel = telegram(config, "getChat", chat_id=config["channel"])
    member = telegram(config, "getChatMember", chat_id=channel["id"], user_id=me["id"])
    if channel.get("type") != "channel" or member.get("status") != "administrator" or not member.get("can_post_messages"):
        raise RuntimeError("Bot cannot publish in the configured channel")
    config["channel"] = channel["id"]
    print("Telegram channel and posting permissions verified", flush=True)
    if args.dry_run:
        unseen = [r for r in events if not hashes(r, key) & seen]
        print(f"Would publish {len(unseen)} source records; seen fingerprints: {len(seen)}")
        for r in unseen:
            print(r.time.isoformat(), "death" if r.death else "kill", r.opponent)
        return 1 if failures else 0
    sent, skipped = deliver(events, seen, key, config, lambda values: persist(values, args.remote_state))
    print(f"Completed: {sent} published; {skipped} already delivered source records", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
