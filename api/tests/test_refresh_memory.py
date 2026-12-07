"""The ECNL game walk keeps one batch in the session and leaves MLS rows out."""

from __future__ import annotations

import io
import sys
import tracemalloc
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

import refresh_league
from app.database import engine
from app.models import ScheduleGame, ScheduleTeam
from app.refresh import ensure_refresh_tables, upsert_published
import app.refresh as refresh

HOME_SOURCE = 910001001
AWAY_SOURCE = 910001002
LATER_HOME = 910001003
LATER_AWAY = 910001004
FAIL_HOME = 910001005
FAIL_AWAY = 910001006
BATCH = 8


def _team(name: str, source_id: int | None, *, source: str = "athleteone", external_id: int | None = None, tier: str = "ECNL") -> ScheduleTeam:
    return ScheduleTeam(
        name=name,
        age_group="U13",
        tier=tier,
        conference="Probe Conference",
        city="Jacksonville",
        state="FL",
        source_id=source_id,
        gender="boys",
        source=source,
        external_id=external_id,
    )


def _game(
    home: ScheduleTeam,
    away: ScheduleTeam,
    kickoff: datetime,
    venue: str,
    status: str,
    source_id: int | None,
    *,
    city: str = "Jacksonville",
    state: str = "FL",
    home_score: int | None = None,
    away_score: int | None = None,
    source: str = "athleteone",
    external_id: int | None = None,
) -> ScheduleGame:
    return ScheduleGame(
        home_team_id=home.id,
        away_team_id=away.id,
        starts_at=kickoff,
        venue_name=venue,
        city=city,
        state=state,
        timezone="America/New_York",
        event=None,
        status=status,
        home_score=home_score,
        away_score=away_score,
        is_conference_game=True,
        competition_kind="conference",
        source_id=source_id,
        source=source,
        external_id=external_id,
    )


def _row(
    source_id: int,
    home_source: int,
    away_source: int,
    kickoff: datetime,
    venue: str,
    status: str,
    home_score: int | None = None,
    away_score: int | None = None,
) -> dict:
    return {
        "source_id": source_id,
        "home_source_id": home_source,
        "away_source_id": away_source,
        "starts_at": kickoff.isoformat(),
        "timezone": "America/New_York",
        "venue_name": venue,
        "city": "Jacksonville",
        "state": "FL",
        "event": None,
        "status": status,
        "home_score": home_score,
        "away_score": away_score,
    }


def _team_row(source_id: int, name: str) -> dict:
    return {
        "source_id": source_id,
        "name": name,
        "age_group": "U13",
        "tier": "ECNL",
        "conference": "Probe Conference",
        "city": "Jacksonville",
        "state": "FL",
        "gender": "boys",
    }


class RefreshMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        ensure_refresh_tables()
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    DELETE FROM game
                    WHERE source_id BETWEEN 910001201 AND 910001499
                       OR external_id BETWEEN 910001301 AND 910001499
                       OR home_team_id IN (
                            SELECT id FROM team
                            WHERE name LIKE 'Probe Memory %'
                               OR source_id BETWEEN 910001001 AND 910001006
                               OR external_id BETWEEN 910001011 AND 910001012
                       )
                       OR away_team_id IN (
                            SELECT id FROM team
                            WHERE name LIKE 'Probe Memory %'
                               OR source_id BETWEEN 910001001 AND 910001006
                               OR external_id BETWEEN 910001011 AND 910001012
                       )
                    """
                )
            )
            connection.execute(
                text(
                    """
                    DELETE FROM team
                    WHERE name LIKE 'Probe Memory %'
                       OR source_id BETWEEN 910001001 AND 910001006
                       OR external_id BETWEEN 910001011 AND 910001012
                    """
                )
            )

    def test_game_walk_keeps_one_batch_and_skips_mls_rows(self) -> None:
        now = datetime.now(UTC)
        recent = now - timedelta(days=2)
        old = now - timedelta(days=9)
        upcoming = now + timedelta(days=3)
        extra_base = now - timedelta(days=3)
        with Session(engine) as session:
            home = _team("Probe Memory Home", HOME_SOURCE)
            away = _team("Probe Memory Away", AWAY_SOURCE)
            mls_home = _team("Probe Memory MLS Home", None, source="mls-assist", external_id=910001011, tier="MLS-NEXT")
            mls_away = _team("Probe Memory MLS Away", None, source="mls-assist", external_id=910001012, tier="MLS-NEXT")
            session.add_all((home, away, mls_home, mls_away))
            session.flush()
            updates = []
            for index in range(20):
                kickoff = recent + timedelta(hours=index)
                session.add(
                    _game(home, away, kickoff, f"Probe Memory Stored {index}", "COMPLETED", 910001201 + index, home_score=1, away_score=0)
                )
                updates.append(_row(910001201 + index, HOME_SOURCE, AWAY_SOURCE, kickoff, f"Probe Memory Updated {index}", "COMPLETED", 3, 1))
            skipped = []
            for index in range(10):
                kickoff = old + timedelta(hours=index)
                session.add(_game(home, away, kickoff, f"Probe Memory Old {index}", "COMPLETED", 910001301 + index, home_score=1, away_score=0))
                skipped.append(_row(910001301 + index, HOME_SOURCE, AWAY_SOURCE, kickoff, f"Probe Memory Old Changed {index}", "COMPLETED", 9, 0))
            for index in range(15):
                session.add(
                    _game(
                        home,
                        away,
                        extra_base + timedelta(hours=index),
                        f"Probe Memory Extra {index}",
                        "SCHEDULED",
                        910001401 + index,
                        city="Orlando",
                    )
                )
            session.add(
                _game(
                    home,
                    away,
                    recent,
                    "Probe Memory MLS Twin",
                    "SCHEDULED",
                    None,
                    city="Austin",
                    state="TX",
                    source="mls-assist",
                    external_id=910001320,
                )
            )
            for index in range(10):
                session.add(
                    _game(
                        mls_home,
                        mls_away,
                        recent + timedelta(days=1, hours=index),
                        f"Probe Memory MLS {index}",
                        "SCHEDULED",
                        None,
                        city="Austin",
                        state="TX",
                        source="mls-assist",
                        external_id=910001321 + index,
                    )
                )
            session.commit()

        new_rows = [
            _row(910001450 + index, HOME_SOURCE, AWAY_SOURCE, upcoming + timedelta(hours=index), f"Probe Memory New {index}", "SCHEDULED")
            for index in range(6)
        ]
        payload = {
            "teams": [_team_row(HOME_SOURCE, "Probe Memory Home"), _team_row(AWAY_SOURCE, "Probe Memory Away")],
            "games": updates + skipped + new_rows,
        }
        with engine.connect() as connection:
            stored_before = int(connection.execute(text("SELECT count(*) FROM game")).scalar() or 0)

        tracemalloc.start()
        with Session(engine) as session:
            full_count = len(list(session.scalars(select(ScheduleGame)).all()))
        _, full_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        commits = {"n": 0}

        def _count_commit(session: Session) -> None:
            commits["n"] += 1

        event.listen(Session, "after_commit", _count_commit)
        try:
            tracemalloc.start()
            with redirect_stdout(io.StringIO()) as stdout:
                counts = upsert_published(payload, refresh_standings=False, batch_size=BATCH)
            _, batched_peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
        finally:
            event.remove(Session, "after_commit", _count_commit)

        walk = refresh.last_game_walk
        printed = stdout.getvalue()
        report = (
            f"peak_games_in_session={walk.peak_games_in_session} "
            f"games_left_after_batch={walk.games_left_after_batch} "
            f"mls_rows_loaded={walk.mls_rows_loaded} "
            f"batches={walk.batches} "
            f"examined={walk.examined} "
            f"stored_before={stored_before} "
            f"commits={commits['n']} "
            f"tracemalloc_batched_peak={batched_peak} "
            f"tracemalloc_full_table_peak={full_peak} "
            f"full_table_games={full_count}"
        )
        print(report, flush=True)
        self.assertIn("Games started seven-day window", printed)
        self.assertIn("Games finished examined=36 written=26 skipped=10 old completed games", printed)
        self.assertIn("Games memory peak_in_session=8 left_after_batch=0 mls_loaded=0 batches=5", printed)
        self.assertEqual(walk.peak_games_in_session, BATCH, report)
        self.assertEqual(walk.games_left_after_batch, 0, report)
        self.assertEqual(walk.mls_rows_loaded, 0, report)
        self.assertEqual(walk.batches, 5, report)
        self.assertEqual(walk.examined, 36, report)
        self.assertGreater(stored_before, walk.peak_games_in_session, report)
        self.assertGreaterEqual(commits["n"], walk.batches, report)
        self.assertEqual((counts.games, counts.scores), (26, 20))
        self.assertLess(walk.peak_games_in_session, full_count, report)

        with engine.connect() as connection:
            updated = connection.execute(
                text("SELECT venue_name, home_score, away_score FROM game WHERE source_id = 910001201")
            ).one()
            old_row = connection.execute(
                text("SELECT venue_name, home_score, away_score FROM game WHERE source_id = 910001301")
            ).one()
            extra = connection.execute(text("SELECT city FROM game WHERE source_id = 910001401")).one()
            twin = connection.execute(
                text("SELECT source, city, venue_name, source_id FROM game WHERE external_id = 910001320")
            ).one()
            mls = connection.execute(
                text("SELECT source, city FROM game WHERE external_id = 910001321")
            ).one()
            inserted = connection.execute(text("SELECT count(*) FROM game WHERE source_id BETWEEN 910001450 AND 910001455")).scalar()
        self.assertEqual((updated.venue_name, updated.home_score, updated.away_score), ("Probe Memory Updated 0", 3, 1))
        self.assertEqual((old_row.venue_name, old_row.home_score, old_row.away_score), ("Probe Memory Old 0", 1, 0))
        self.assertEqual(extra.city, "Orlando")
        self.assertEqual((twin.source, twin.city, twin.venue_name, twin.source_id), ("mls-assist", "Austin", "Probe Memory MLS Twin", None))
        self.assertEqual((mls.source, mls.city), ("mls-assist", "Austin"))
        self.assertEqual(inserted, 6)

    def test_later_batch_reloads_a_game_committed_by_the_previous_batch(self) -> None:
        kickoff = datetime.now(UTC) - timedelta(days=1)
        payload = {
            "teams": [_team_row(LATER_HOME, "Probe Memory Later Home"), _team_row(LATER_AWAY, "Probe Memory Later Away")],
            "games": [
                _row(910001470, LATER_HOME, LATER_AWAY, kickoff, "Probe Memory First", "COMPLETED", 1, 0),
                _row(910001470, LATER_HOME, LATER_AWAY, kickoff, "Probe Memory Second", "COMPLETED", 2, 1),
            ],
        }
        counts = upsert_published(payload, refresh_standings=False, batch_size=1)
        walk = refresh.last_game_walk
        self.assertEqual(walk.peak_games_in_session, 1)
        self.assertEqual(walk.games_left_after_batch, 0)
        self.assertEqual(walk.mls_rows_loaded, 0)
        self.assertEqual(walk.batches, 2)
        self.assertEqual(counts.games, 2)
        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT venue_name, home_score, away_score FROM game WHERE source_id = 910001470")
            ).all()
        self.assertEqual([(row.venue_name, row.home_score, row.away_score) for row in rows], [("Probe Memory Second", 2, 1)])

    def test_mls_failure_keeps_the_ecnl_commit(self) -> None:
        kickoff = datetime.now(UTC) - timedelta(hours=3)
        payload = {
            "teams": [_team_row(FAIL_HOME, "Probe Memory Fail Home"), _team_row(FAIL_AWAY, "Probe Memory Fail Away")],
            "games": [_row(910001480, FAIL_HOME, FAIL_AWAY, kickoff, "Probe Memory Kept", "COMPLETED", 2, 0)],
        }
        with engine.connect() as connection:
            before = int(connection.execute(text("SELECT COALESCE(MAX(id), 0) FROM data_refresh")).scalar() or 0)

        def _upsert(body: dict, full_pass: bool = False):
            return upsert_published(body, refresh_standings=False, full_pass=full_pass)

        try:
            with (
                patch("refresh_league.load", return_value=payload),
                patch("refresh_league.capture_live"),
                patch("refresh_league.upsert_published", side_effect=_upsert),
                patch("refresh_league.ingest_mls", side_effect=RuntimeError("mls-down")),
                redirect_stdout(io.StringIO()) as stdout,
            ):
                code = refresh_league.run()
            printed = stdout.getvalue()
            self.assertEqual(code, 0)
            self.assertIn("MLS NEXT started", printed)
            self.assertIn("MLS NEXT skipped RuntimeError: mls-down", printed)
            self.assertIn("League refresh success", printed)
            with engine.connect() as connection:
                game = connection.execute(
                    text("SELECT venue_name, home_score FROM game WHERE source_id = 910001480")
                ).one()
                refresh_row = connection.execute(
                    text("SELECT status FROM data_refresh WHERE id > :before AND job = 'schedule' ORDER BY id DESC LIMIT 1"),
                    {"before": before},
                ).one()
            self.assertEqual((game.venue_name, game.home_score), ("Probe Memory Kept", 2))
            self.assertEqual(refresh_row.status, "success")
        finally:
            with engine.begin() as connection:
                connection.execute(text("DELETE FROM data_refresh WHERE id > :before"), {"before": before})


if __name__ == "__main__":
    unittest.main()
