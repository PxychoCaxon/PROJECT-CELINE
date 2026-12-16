import unittest
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from celine.bridge import Presence
from celine.language import Character, InvalidModelOutput, validate
from celine.world import World, wall_candidates


class Rules(unittest.TestCase):
    def setUp(self):
        self.w = World()

    def test_day_is_reproducible_and_contiguous(self):
        day = date(2026, 11, 23)
        slots = self.w.day(day)
        self.assertEqual(slots, World().day(day))
        self.assertTrue(all(s.end > s.start for s in slots))
        self.assertTrue(all(a.end == b.start for a, b in zip(slots, slots[1:])))
        self.assertEqual(slots[-1].end - slots[0].start, timedelta(days=1))
        self.assertEqual(
            next(s for s in slots if s.kind == "session").start.astimezone(self.w.zone).hour, 10
        )

    def test_card_merges_legacy_and_v2_fields(self):
        identity = Character().identity
        for item in ("Core Identity", "white room", "<START>", "assigned participant", "neural"):
            self.assertIn(item, identity)
        self.assertNotIn("{{user}}", identity)

    def test_relative_and_ambiguous_time(self):
        t = datetime(2026, 11, 23, 18, tzinfo=UTC)
        self.assertEqual(
            self.w.resolve("tomorrow 8 pm", t), datetime(2026, 11, 24, 14, 30, tzinfo=UTC)
        )
        for expression in ("tomorrow 8", "tomorrow 8:15", "tomorrow 29:00", "2026-02-30 20:00"):
            self.assertIsNone(self.w.resolve(expression, t))

    def test_dst_gap_and_fold(self):
        from datetime import time

        ny = ZoneInfo("America/New_York")
        self.assertEqual(len(wall_candidates(date(2026, 3, 8), time(2, 30), ny)), 0)
        self.assertEqual(len(wall_candidates(date(2026, 11, 1), time(1, 30), ny)), 2)

    def test_presence_dedup_throttle_and_reconnect(self):
        p = Presence(20)
        for i, kind in enumerate(("sleep", "read", "session", "waiting")):
            desired = self.w.presence(kind)
            self.assertTrue(p.due(desired, i * 20))
            p.applied(desired, i * 20)
            self.assertFalse(p.due(desired, i * 20 + 60))
            self.assertFalse(p.due(("online", "other"), i * 20 + 1))
        p.last = None
        self.assertTrue(p.due(desired, 85))

    def test_untrusted_proposals(self):
        with self.assertRaises(InvalidModelOutput):
            validate({"action": "execute"}, "hello")
        with self.assertRaises(InvalidModelOutput):
            validate({"action": "cancel", "evidence": "invented"}, "hello")
        _, facts = validate(
            {
                "action": "none",
                "facts": [{"topic": "coffee", "quote": "i like coffee", "confidence": 1}],
            },
            "hello",
        )
        self.assertEqual(facts, [])
