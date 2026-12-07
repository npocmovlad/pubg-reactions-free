"""Create an opaque baseline exclusively from public source records; no database or Telegram history is read."""
import os
import dedup
from reaction_runner import collect, hashes

events, failures = collect()
if failures:
    raise RuntimeError("Both public sources must be available for initialization")
seen = set()
for event in events:
    seen.update(hashes(event, os.environ["TELEGRAM_BOT_TOKEN"]))
dedup.save("state/seen.json", seen)
print("Public source baseline:", len(events), "records,", len(seen), "opaque fingerprints")
