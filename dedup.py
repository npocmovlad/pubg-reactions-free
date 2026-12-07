"""Only keyed, irreversible event fingerprints are stored in the repository."""
import hashlib
import hmac
import json
import re
from datetime import datetime
from pathlib import Path


def fingerprint(value, key):
    return hmac.new(key.encode(), value.encode(), hashlib.sha256).hexdigest()


def event_hashes(account, opponent, event_time, death, url, key, match_key=None):
    result = {fingerprint("url|" + url, key)} if url else set()
    if match_key:
        result.add(fingerprint("match|" + match_key, key))
    try:
        stamp = event_time if isinstance(event_time, datetime) else datetime.fromisoformat(event_time.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("Event time must include timezone")
        second = int(stamp.timestamp())
        for offset in (-1, 0, 1):
            result.add(fingerprint(f"event|{account}|{opponent.casefold()}|{int(death)}|{second + offset}", key))
    except (ValueError, TypeError, AttributeError):
        pass
    return result


def load(path):
    data = json.loads(Path(path).read_text())
    if data.get("version") != 3 or not isinstance(data.get("seen"), list):
        raise ValueError("Missing or unsupported deduplication state; refusing a fresh start")
    if any(not isinstance(v, str) or not re.fullmatch(r"[a-f0-9]{64}", v) for v in data["seen"]):
        raise ValueError("Invalid deduplication state")
    return set(data["seen"])


def save(path, seen):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"version": 3, "seen": sorted(seen)}, indent=2) + "\n")
    temporary.replace(path)
