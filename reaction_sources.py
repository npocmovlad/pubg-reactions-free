from dataclasses import dataclass, field
from datetime import datetime
import re
from urllib.parse import quote

import clips_all
from bot import request_json, ServiceError


@dataclass
class Reaction:
    opponent: str
    time: datetime
    death: bool
    links: dict = field(default_factory=dict)
    match_key: str | None = None


def report(account, name):
    data = request_json("PUBG Report", f"https://api.pubg.report/v1/players/{quote(account, safe='')}/streams",
                        {"Accept": "application/json", "User-Agent": "PUBG-Kill-Bot/1.0"})
    if data is None:
        return []
    if not isinstance(data, dict) or any(not isinstance(g, list) for g in data.values()):
        raise ServiceError("PUBG Report", "unexpected response format")
    result = []
    for group in data.values():
        for event in group:
            if not isinstance(event, dict) or event.get("Event") not in {"LogPlayerKill", "LogPlayerKillV2", "LogPlayerDeath"}:
                continue
            killer, victim = event.get("Killer"), event.get("Victim")
            if not isinstance(killer, str) or not isinstance(victim, str):
                continue
            if name.casefold() not in {killer.casefold(), victim.casefold()} or killer.casefold() == victim.casefold():
                continue
            video = str(event.get("VideoID", "")).removeprefix("v")
            if not re.fullmatch(r"\d+", video):
                continue
            try:
                timestamp = datetime.fromisoformat(event["TimeEvent"].replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    continue
            except (KeyError, ValueError, AttributeError):
                continue
            death = victim.casefold() == name.casefold()
            link = f"https://www.twitch.tv/videos/{video}"
            offset = re.fullmatch(r"(\d+):([0-5]?\d):([0-5]?\d)", str(event.get("TimeDiff", "")))
            if offset:
                h, m, s = map(int, offset.groups())
                link += f"?t={h}h{m}m{s}s"
            match = event.get("MatchID", "")
            attack = str(event.get("AttackID", ""))
            match_key = f"{match}/{attack}/{victim.casefold()}" if re.fullmatch(r"[A-Za-z0-9_-]+", str(match)) and attack.isdigit() else None
            result.append(Reaction(killer if death else victim, timestamp, death, {"Twitch": link}, match_key))
    return result


def clips(account):
    return [Reaction(name, timestamp, death, {"PUBG Clips": url})
            for name, timestamp, url, death in clips_all.read_reactions(account)]
