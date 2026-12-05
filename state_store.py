"""Authenticated, encrypted SQLite snapshots for scheduled runs."""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import sqlite3

from cryptography.fernet import Fernet

DB = Path("history.sqlite3")
SNAPSHOT = Path("state/history.enc")
BASELINE = Path(".state-baseline")


def validate(data):
    if not data.startswith(b"SQLite format 3\x00"):
        raise ValueError("Invalid database snapshot")
    with sqlite3.connect(":memory:") as connection:
        connection.deserialize(data)
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Corrupt database snapshot")
        for table in ("posts", "matches", "initialized", "clip_candidates"):
            connection.execute(f"SELECT 1 FROM {table} LIMIT 1")


def digest(data):
    # SQLite backup can change header counters without changing any records.
    with sqlite3.connect(":memory:") as connection:
        connection.deserialize(data)
        logical = "\n".join(connection.iterdump()).encode("utf-8")
    return hashlib.sha256(logical).hexdigest()


def restore():
    # Missing history must never silently turn into a fresh bot and repeat posts.
    raw = gzip.decompress(Fernet(os.environ["STATE_KEY"]).decrypt(SNAPSHOT.read_bytes()))
    validate(raw)
    DB.write_bytes(raw)
    DB.chmod(0o600)
    BASELINE.write_text(digest(raw))
    print("History restored and verified")


def save():
    if not DB.exists() or not BASELINE.exists():
        raise ValueError("History was not restored; refusing to replace snapshot")
    with sqlite3.connect(DB) as source, sqlite3.connect(":memory:") as copy:
        source.backup(copy)
        raw = copy.serialize()
    validate(raw)
    if digest(raw) == BASELINE.read_text():
        print("History unchanged")
        return
    encrypted = Fernet(os.environ["STATE_KEY"]).encrypt(gzip.compress(raw, mtime=0))
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    temp = SNAPSHOT.with_suffix(".tmp")
    temp.write_bytes(encrypted)
    temp.replace(SNAPSHOT)
    print("Encrypted history checkpoint saved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("restore", "save"))
    args = parser.parse_args()
    {"restore": restore, "save": save}[args.operation]()
