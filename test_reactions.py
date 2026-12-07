import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import dedup
from reaction_sources import Reaction
import reaction_runner as runner

TIME = datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc)
KEY = "test-only-key"


class ReactionsTest(unittest.TestCase):
    def event(self, **kw):
        return Reaction(kw.get("opponent", "Streamer"), kw.get("time", TIME), kw.get("death", False), kw.get("links", {"PUBG Clips": "https://pubgclips.com/pubg/account.test/reaction"}), kw.get("match_key"))

    def test_same_reaction_across_sources_and_restarts_is_sent_once(self):
        clip = self.event()
        report = self.event(opponent="STREAMER", links={"Twitch": "https://www.twitch.tv/videos/123?t=1h2m3s"}, time=TIME + timedelta(milliseconds=400), match_key="match/1/streamer")
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "seen.json"
            dedup.save(state, set())
            with patch.object(runner, "telegram", return_value={"message_id": 1}) as send, patch.object(runner.time, "sleep"):
                sent, _ = runner.deliver([clip, report], dedup.load(state), KEY, {"channel": "@test"}, lambda values: dedup.save(state, values))
                self.assertEqual(sent, 1)
                runner.deliver([report, clip], dedup.load(state), KEY, {"channel": "@test"}, lambda values: dedup.save(state, values))
                self.assertEqual(send.call_count, 1)
            serialized = state.read_text()
            self.assertNotIn("Streamer", serialized)
            self.assertNotIn("twitch", serialized)
            self.assertNotIn("2026", serialized)

    def test_different_events_are_not_suppressed(self):
        first = runner.hashes(self.event(), KEY)
        another = self.event(time=TIME + timedelta(seconds=20), links={"PUBG Clips": "https://pubgclips.com/pubg/account.test/another"})
        self.assertFalse(first & runner.hashes(another, KEY))

    def test_state_is_keyed_and_fails_closed(self):
        self.assertNotEqual(runner.hashes(self.event(), "one"), runner.hashes(self.event(), "two"))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            with self.assertRaises(FileNotFoundError):
                dedup.load(path)
            path.write_text('{"version":3,"seen":["invalid"]}')
            with self.assertRaises(ValueError):
                dedup.load(path)

    def test_a_failed_source_does_not_block_the_other(self):
        with patch.object(runner.reaction_sources, "report", side_effect=RuntimeError("offline")), patch.object(runner.reaction_sources, "clips", return_value=[self.event()]):
            records, failures = runner.collect()
        self.assertEqual(len(records), 1)
        self.assertEqual(failures, ["Report"])

    def test_failed_send_remains_eligible_for_retry(self):
        seen = set()
        with patch.object(runner, "telegram", side_effect=RuntimeError("rejected")):
            with self.assertRaises(RuntimeError):
                runner.deliver([self.event()], seen, KEY, {"channel": "@test"}, lambda _: None)
        self.assertFalse(seen)


if __name__ == "__main__":
    unittest.main()
