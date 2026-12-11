"""The bare-number peel, the pitch that stays visible, and the pin snapshot keys.

This module does not open the database.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ingestion.normalizer import complex_name, display_field_name, mls_field_assignment, split_venue, stored_mls_place
from app.mls_pin_rekey import DELETE_KEYS, KEEP_KEYS, UNTOUCHED_KEY

SNAPSHOT = Path(__file__).resolve().parents[1] / "scripts" / "snapshots" / "mls-field-cleanup-2026-12-11.json"


class FieldSplitTests(unittest.TestCase):
    def test_peels_a_trailing_number_only_after_field_pitch_or_court(self) -> None:
        self.assertEqual(split_venue("Central Park #3"), ("Central Park", "3"))
        self.assertEqual(split_venue("Matt Park - Field 2"), ("Matt Park", "2"))
        self.assertEqual(split_venue("Crocker Amazon Soccer Field 3"), ("Crocker Amazon Soccer", "3"))
        self.assertEqual(split_venue("IMG Academy Field - 11"), ("IMG Academy Field", "11"))
        self.assertEqual(split_venue("IMG Academy Field – 11"), ("IMG Academy Field", "11"))
        self.assertEqual(split_venue("IMG Academy Field - #2"), ("IMG Academy Field", "2"))
        self.assertEqual(split_venue("IMG Academy Fields - 4"), ("IMG Academy Fields", "4"))
        self.assertEqual(split_venue("Owl Hollow Soccer Field - #3"), ("Owl Hollow Soccer Field", "3"))
        self.assertEqual(split_venue("Crocker Amazon Soccer Field - 5"), ("Crocker Amazon Soccer Field", "5"))
        self.assertEqual(split_venue("Station - 12"), ("Station - 12", ""))
        self.assertEqual(split_venue("Legends FC - Del Mar"), ("Legends FC - Del Mar", ""))
        self.assertEqual(split_venue("Atlanta United Training Ground - 5"), ("Atlanta United Training Ground - 5", ""))
        self.assertEqual(split_venue("Bomberos Field Park - #1"), ("Bomberos Field Park", "1"))
        self.assertEqual(split_venue("PDA Soccer Complex - Field 5 Turf"), ("PDA Soccer Complex - Field 5 Turf", ""))
        self.assertEqual(split_venue("The National Training Center - NTC 4"), ("The National Training Center - NTC 4", ""))
        self.assertEqual(split_venue("McNamara Park - 11v11"), ("McNamara Park - 11v11", ""))
        self.assertEqual(split_venue("2. Woodside High School Bradley Stadium Field"), ("2. Woodside High School Bradley Stadium Field", ""))
        self.assertEqual(split_venue("TBD"), ("TBD", ""))

    def test_display_keeps_a_stored_pitch_and_shows_a_peeled_number(self) -> None:
        self.assertEqual(display_field_name("IMG Academy Field - 11", None), "11")
        self.assertEqual(display_field_name("IMG Academy Field", "11"), "11")
        self.assertEqual(display_field_name("Davis Park", "Field 2"), "Field 2")
        self.assertEqual(display_field_name("Elon Park - Field 2", "Field 2"), "Field 2")
        self.assertIsNone(display_field_name("Elon Park - Field 2", None))
        self.assertIsNone(display_field_name("Atlanta United Training Ground - 5", None))
        self.assertIsNone(display_field_name("TBD", None))
        self.assertIsNone(display_field_name("TBD - Field 2", None))

    def test_stored_place_leaves_tbd_and_a_second_pass_alone(self) -> None:
        self.assertEqual(stored_mls_place("IMG Academy Field - 11"), ("IMG Academy Field", "11"))
        self.assertEqual(stored_mls_place("TBD"), ("TBD", None))
        self.assertEqual(stored_mls_place("Atlanta United Training Ground - 5"), ("Atlanta United Training Ground - 5", None))
        self.assertEqual(mls_field_assignment("IMG Academy Field - 11", None), ("IMG Academy Field", "11"))
        self.assertIsNone(mls_field_assignment("IMG Academy Field", "11"))
        self.assertIsNone(mls_field_assignment("TBD", None))
        self.assertEqual(complex_name("IMG Academy Field - 6"), "IMG Academy Field")
        self.assertEqual(complex_name("Atlanta United Training Ground - 5"), "Atlanta United Training Ground - 5")

    def test_snapshot_lists_only_the_nine_pin_rows(self) -> None:
        payload = json.loads(SNAPSHOT.read_text())
        deleted = {row["venue_key"] for row in payload["pins_deleted"]}
        kept = {row["venue_key"] for row in payload["pins_kept"]}
        self.assertEqual(deleted, set(DELETE_KEYS))
        self.assertEqual(kept, set(KEEP_KEYS))
        self.assertNotIn(UNTOUCHED_KEY, deleted | kept)
        self.assertEqual(payload["ecnl_keys_changed"], [])
        self.assertEqual(payload["counts"]["games"], len(payload["games"]))
        self.assertEqual(payload["counts"]["peel_games"], 96)
        self.assertTrue(all(row["field_name"] is None for row in payload["games"]))
        self.assertTrue(any(row["venue_name"] == "IMG Academy Field - 11" for row in payload["games"]))


if __name__ == "__main__":
    unittest.main()
