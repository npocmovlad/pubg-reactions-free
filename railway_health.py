"""Check the production worker and back up only public-source fingerprints."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

import dedup

ORIGIN = "https://pubg-kill-bot-production.up.railway.app"
STATE = Path("state/seen.json")


def get_json(path):
    request = urllib.request.Request(ORIGIN + path, headers={"Cache-Control": "no-cache", "User-Agent": "PUBG-reactions-health/1"})
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(10485761)
        if len(data) > 10485760:
            raise ValueError("Unexpected response size")
        return json.loads(data)


def verify():
    status = get_json("/healthz")
    if status.get("publishing_enabled") is False:
        print("Railway publishing is paused; no recovery requested.", flush=True)
        return False
    now = datetime.now(timezone.utc)
    for name in ("last_success_at", "last_delivery_cycle_at"):
        stamp = datetime.fromisoformat(status[name])
        age = (now - stamp).total_seconds()
        if not -60 <= age <= 360:
            raise ValueError("Production check is stale: " + name)
    if status.get("publishing_enabled") is not True or status.get("ok") is not True:
        raise ValueError("Production publishing is unhealthy")
    if status.get("last_exit_code") != 0 or status.get("consecutive_failures") != 0:
        raise ValueError("The latest source or delivery check failed")
    print("Railway production verified: " + status["last_delivery_cycle_at"], flush=True)
    return True


def checkpoint():
    payload = get_json("/public-state")
    if not isinstance(payload, dict) or set(payload) != {"version", "seen"} or payload["version"] != 3:
        raise ValueError("Unexpected public-state format")
    values = payload["seen"]
    if not isinstance(values, list) or not values or not all(isinstance(x, str) and len(x) == 64 and all(c in "0123456789abcdef" for c in x) for x in values):
        raise ValueError("Invalid public fingerprints")
    existing = dedup.load(STATE)
    incoming = set(values)
    if not existing or not existing.intersection(incoming):
        raise ValueError("Fingerprint baseline or key mismatch; refusing to replace history")
    merged = existing | incoming
    if merged != existing:
        dedup.save(STATE, merged)
        print("Public-state backup updated: " + str(len(merged)) + " fingerprints", flush=True)
    else:
        print("Public-state backup current: " + str(len(merged)) + " fingerprints", flush=True)


def main():
    for attempt in range(3):
        try:
            if verify():
                checkpoint()
            return
        except (OSError, ValueError, KeyError, TypeError) as error:
            print("Railway check failed: " + type(error).__name__ + ": " + str(error), flush=True)
            if attempt == 2:
                raise
            time.sleep(20)


if __name__ == "__main__":
    main()
