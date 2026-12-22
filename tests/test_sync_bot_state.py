#!/usr/bin/env python3
# z254: the bot_state row sets updated_at on every push (it read 2026-10-26, the insert default, while generated_at moved).
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import sync_bot_state as sbs  # noqa: E402


class BotStateRow(unittest.TestCase):
    def test_updated_at_set_on_every_push(self):
        r = sbs.row({"trades": []}, "2026-12-22T18:35:23Z", now=datetime(2026, 12, 22, 18, 35, 30, tzinfo=timezone.utc))
        self.assertEqual(r, {"id": "journal", "doc": {"trades": []}, "generated_at": "2026-12-22T18:35:23Z",
                             "updated_at": "2026-12-22T18:35:30Z"})
        self.assertIsNone(sbs.row({}, "")["generated_at"])
        self.assertTrue(sbs.row({}, None)["updated_at"].endswith("Z"))


if __name__ == "__main__":
    unittest.main()
