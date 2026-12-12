"""GET /teams keeps one catalog per gender, league, and age. A schedule success drops it."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.orm import Session

import refresh_league
from app.database import engine
from app.main import app
from app.models import Base, DataRefresh, ScheduleTeam
from app.refresh import RefreshCounts, complete_refresh, ensure_refresh_tables, open_refresh
from app.team_catalog import (
    CATALOG_TTL_SECONDS,
    REFRESH_CHECK_SECONDS,
    CatalogKey,
    get_catalog,
    reset_team_catalog,
)

BOYS = "Probe Catalog Boys"
GIRLS = "Probe Catalog Girls"
MLS = "Probe Catalog MLS"
LATE = "Probe Catalog Late"
FIELDS = {
    "id",
    "name",
    "age_group",
    "tier",
    "conference",
    "city",
    "state",
    "gender",
    "club_id",
    "club_key",
    "logo_url",
    "league",
}


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class TeamCatalogTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        ensure_refresh_tables()
        reset_team_catalog()
        self.statements: list[str] = []
        self._refresh_floor = 0

        def capture(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
            self.statements.append(statement)

        self._capture = capture
        event.listen(engine, "before_cursor_execute", capture)
        with engine.connect() as connection:
            self._refresh_floor = int(connection.execute(text("SELECT COALESCE(MAX(id), 0) FROM data_refresh")).scalar() or 0)
        self._cleanup()

    def tearDown(self) -> None:
        event.remove(engine, "before_cursor_execute", self._capture)
        self._cleanup()
        reset_team_catalog()

    def _cleanup(self) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    DELETE FROM game
                    WHERE home_team_id IN (SELECT id FROM team WHERE name LIKE 'Probe Catalog%')
                       OR away_team_id IN (SELECT id FROM team WHERE name LIKE 'Probe Catalog%')
                    """
                )
            )
            connection.execute(text("DELETE FROM team WHERE name LIKE 'Probe Catalog%'"))
            connection.execute(
                text("DELETE FROM data_refresh WHERE id > :floor"),
                {"floor": self._refresh_floor},
            )

    def _add_team(self, name: str, gender: str, tier: str, age_group: str = "U15", city: str = "Jacksonville") -> int:
        with Session(engine) as session:
            team = ScheduleTeam(
                name=name,
                age_group=age_group,
                tier=tier,
                conference="Probe Catalog East",
                city=city,
                state="FL",
                gender=gender,
            )
            session.add(team)
            session.commit()
            session.refresh(team)
            return int(team.id)

    def _seed(self) -> dict[str, int]:
        return {
            "boys": self._add_team(BOYS, "boys", "ECNL", city="Jacksonville"),
            "girls": self._add_team(GIRLS, "girls", "ECNL", city="Tampa"),
            "mls": self._add_team(MLS, "boys", "MLS-NEXT", city="Miami"),
        }

    def _names(self, response) -> list[str]:
        self.assertEqual(response.status_code, 200, response.text)
        return [row["name"] for row in response.json()]

    def test_cache_hit_skips_the_database(self) -> None:
        self._seed()
        with TestClient(app) as client:
            self.statements.clear()
            first = client.get("/teams", params={"gender": "boys"})
            self.assertTrue(self.statements)
            self.assertIn(BOYS, self._names(first))
            self.assertNotIn(GIRLS, self._names(first))
            self.assertNotIn(MLS, self._names(first))
            row = next(item for item in first.json() if item["name"] == BOYS)
            self.assertTrue(FIELDS <= set(row))
            self.assertEqual(row["city"], "Jacksonville")
            self.assertEqual(row["state"], "FL")
            self.assertIsNone(row["logo_url"])
            self.assertEqual(row["league"], "ecnl")
            self.assertTrue(first.headers["content-type"].startswith("application/json"))

            cached = get_catalog(CatalogKey(gender="boys", league="ecnl", age_group=""))
            self.assertIsInstance(cached, bytes)
            self.assertIs(get_catalog(CatalogKey(gender="boys", league="ecnl", age_group="")), cached)

            self.statements.clear()
            second = client.get("/teams", params={"gender": "boys"})
            self.assertEqual(self.statements, [])
            self.assertEqual(second.content, first.content)
            self.assertEqual(second.content, cached)

            self.statements.clear()
            spelled = client.get("/teams", params={"gender": "Boys", "league": "ecnl"})
            omitted = client.get("/teams")
            self.assertEqual(self.statements, [])
            self.assertEqual(spelled.content, cached)
            self.assertEqual(omitted.content, cached)

            parsed = second.json()
            parsed[0]["city"] = "Changed"
            self.statements.clear()
            third = client.get("/teams", params={"gender": "boys"})
            self.assertEqual(self.statements, [])
            self.assertEqual(third.content, cached)
            self.assertEqual(next(item["city"] for item in third.json() if item["name"] == BOYS), "Jacksonville")

    def test_gender_and_league_do_not_share_a_catalog(self) -> None:
        ids = self._seed()
        with TestClient(app) as client:
            self.statements.clear()
            boys = client.get("/teams", params={"gender": "boys"})
            self.assertIn(BOYS, self._names(boys))
            self.assertTrue(self.statements)

            self.statements.clear()
            girls = client.get("/teams", params={"gender": "girls"})
            self.assertTrue(self.statements)
            self.assertIn(GIRLS, self._names(girls))
            self.assertNotIn(BOYS, self._names(girls))
            self.assertEqual(next(item["city"] for item in girls.json() if item["name"] == GIRLS), "Tampa")

            self.statements.clear()
            boys_again = client.get("/teams", params={"gender": "boys"})
            self.assertEqual(self.statements, [])
            self.assertEqual(boys_again.content, boys.content)
            self.assertNotIn(GIRLS, self._names(boys_again))

            self.statements.clear()
            mls = client.get("/teams", params={"gender": "boys", "league": "mls-next"})
            self.assertTrue(self.statements)
            self.assertIn(MLS, self._names(mls))
            self.assertNotIn(BOYS, self._names(mls))
            self.assertEqual(next(item for item in mls.json() if item["name"] == MLS)["league"], "mls-next")
            self.assertEqual(next(item["city"] for item in mls.json() if item["name"] == MLS), "Miami")

            self.statements.clear()
            self.assertEqual(client.get("/teams", params={"gender": "boys"}).content, boys.content)
            self.assertEqual(self.statements, [])

            self.statements.clear()
            younger = client.get("/teams", params={"gender": "boys", "age_group": "U13"})
            self.assertTrue(self.statements)
            self.assertNotIn(BOYS, self._names(younger))

            self.statements.clear()
            found = client.get("/teams", params={"gender": "boys", "q": BOYS})
            self.assertTrue(self.statements)
            self.assertIn(BOYS, self._names(found))
            self.assertTrue(all(BOYS in name for name in self._names(found)))

            self.statements.clear()
            by_id = client.get("/teams", params={"ids": str(ids["boys"])})
            self.assertTrue(self.statements)
            self.assertEqual([row["id"] for row in by_id.json()], [ids["boys"]])
            self.assertEqual(by_id.json()[0]["name"], BOYS)
            self.assertIn("logo_url", by_id.json()[0])
            self.assertIn("city", by_id.json()[0])
            self.assertIn("state", by_id.json()[0])

    def test_finished_schedule_refresh_clears_the_cache(self) -> None:
        self._seed()
        with TestClient(app) as client:
            self.statements.clear()
            first = client.get("/teams", params={"gender": "boys"})
            self.assertIn(BOYS, self._names(first))
            self.assertNotIn(LATE, self._names(first))
            self._add_team(LATE, "boys", "ECNL", city="Orlando")

            self.statements.clear()
            stale = client.get("/teams", params={"gender": "boys"})
            self.assertEqual(self.statements, [])
            self.assertNotIn(LATE, self._names(stale))
            self.assertEqual(stale.content, first.content)

            people_id = open_refresh(datetime(2026, 12, 1, tzinfo=UTC), job="people")
            complete_refresh(people_id, datetime(2026, 12, 1, tzinfo=UTC), RefreshCounts(1, 0, 0))
            self.statements.clear()
            after_people = client.get("/teams", params={"gender": "boys"})
            self.assertEqual(self.statements, [])
            self.assertEqual(after_people.content, first.content)

            with (
                patch("refresh_league.load", side_effect=RuntimeError("probe-catalog-failure")),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(refresh_league.run(), 1)
            self.statements.clear()
            after_failure = client.get("/teams", params={"gender": "boys"})
            self.assertEqual(self.statements, [])
            self.assertNotIn(LATE, self._names(after_failure))

            with (
                patch("refresh_league.load", return_value={"teams": [], "games": []}),
                patch("refresh_league.upsert_published", return_value=RefreshCounts(0, 0, 0)),
                patch("refresh_league.capture_live"),
                patch(
                    "refresh_league.ingest_mls",
                    return_value={"clubs": 0, "teams": 0, "games": 0, "standings": 0, "skipped": 0},
                ),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(refresh_league.run(), 0)
            self.statements.clear()
            fresh = client.get("/teams", params={"gender": "boys"})
            self.assertTrue(self.statements)
            self.assertIn(LATE, self._names(fresh))
            self.assertIn(BOYS, self._names(fresh))

    def test_schedule_success_in_another_process_clears_the_cache(self) -> None:
        self._seed()
        clock = _Clock()
        with patch("app.team_catalog.monotonic", clock), TestClient(app) as client:
            self.statements.clear()
            first = client.get("/teams", params={"gender": "boys"})
            self.assertNotIn(LATE, self._names(first))
            self._add_team(LATE, "boys", "ECNL")
            now = datetime.now(UTC)
            with Session(engine) as session:
                session.add(
                    DataRefresh(
                        job="schedule",
                        started_at=now,
                        finished_at=now,
                        status="success",
                        teams_count=1,
                        games_count=0,
                        scores_count=0,
                    )
                )
                session.commit()
            clock.now += REFRESH_CHECK_SECONDS + 0.1
            self.statements.clear()
            fresh = client.get("/teams", params={"gender": "boys"})
            self.assertTrue(self.statements)
            self.assertLess(clock.now - 1_000.0, CATALOG_TTL_SECONDS)
            self.assertIn(LATE, self._names(fresh))

    def test_ttl_drops_a_catalog_without_a_refresh(self) -> None:
        self._seed()
        clock = _Clock()
        with patch("app.team_catalog.monotonic", clock), TestClient(app) as client:
            first = client.get("/teams", params={"gender": "boys"})
            self.assertNotIn(LATE, self._names(first))
            self._add_team(LATE, "boys", "ECNL")
            clock.now += CATALOG_TTL_SECONDS + 1
            self.statements.clear()
            fresh = client.get("/teams", params={"gender": "boys"})
            self.assertTrue(self.statements)
            self.assertIn(LATE, self._names(fresh))
