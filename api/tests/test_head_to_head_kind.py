"""Direct meetings publish competition_kind without changing venue_type."""

from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

os.environ.setdefault("POSTGRES_USER", "local")
os.environ.setdefault("POSTGRES_PASSWORD", "local")
os.environ.setdefault("POSTGRES_HOST", "127.0.0.1")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("POSTGRES_DB", "local")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.head_to_head import _direct  # noqa: E402

EASTERN = ZoneInfo("America/New_York")


def _game(*, game_id: int, kind: str | None, conference: bool, event: str | None) -> SimpleNamespace:
    return SimpleNamespace(
        id=game_id,
        starts_at=datetime(2026, 11, 21, 15, 0, tzinfo=EASTERN),
        timezone="America/New_York",
        venue_name="Reach 11",
        city="Phoenix",
        state="AZ",
        status="COMPLETED",
        home_team_id=1,
        away_team_id=2,
        home_score=2,
        away_score=1,
        is_conference_game=conference,
        competition_kind=kind,
        event=event,
    )


class DirectKindTests(unittest.TestCase):
    def test_direct_meetings_keep_venue_words_and_publish_the_kind(self) -> None:
        team_a = SimpleNamespace(id=1)
        team_b = SimpleNamespace(id=2)
        meetings = _direct(
            team_a,
            team_b,
            [
                _game(game_id=1, kind="conference", conference=True, event=None),
                _game(game_id=2, kind="conference", conference=True, event="Festival Park"),
                _game(game_id=3, kind="showcase", conference=False, event="ECNL Phoenix"),
                _game(game_id=4, kind="tournament", conference=False, event="West Coast Super Cup"),
                _game(game_id=5, kind="playoff", conference=False, event="ECNL Playoffs"),
                _game(game_id=6, kind=None, conference=False, event=None),
            ],
        )
        self.assertEqual(
            [(game.competition_kind, game.venue_type) for game in meetings.games],
            [
                ("conference", "Home"),
                ("conference", "Showcase"),
                ("showcase", "Showcase"),
                ("tournament", "Showcase"),
                ("playoff", "Showcase"),
                ("showcase", "Showcase"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
