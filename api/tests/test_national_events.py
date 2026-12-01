"""National calendar parsing, kind, and the seven-day download skip."""

from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import engine
from app.ingestion.national_events import (
    SCHEDULE_PAGES,
    competition_kind,
    event_id_from_feature,
    flights_from_schedule,
    game_row_from_match,
    is_league_conference_name,
    national_event_text,
    parse_schedule_page,
    should_skip_game_download,
)
from app.models import LeagueEvent
from app.refresh import ensure_refresh_tables

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _match(match_id: int = 1146636) -> dict:
    return {
        "matchID": match_id,
        "hometeamID": 50719,
        "awayteamID": 50720,
        "homeTeamClubID": 3433,
        "awayTeamClubID": 3434,
        "homeTeam": "Houstonians FC ECNL RL B2010/11",
        "awayTeam": "FC Europa ECNL RL B2010/11",
        "gameDate": "2026-11-21T10:00:00",
        "complex": "Reach 11 Sports Complex",
        "venue": "Field 1",
        "type": "Group Play",
        "friendly": 0,
        "isactive": 1,
    }


class NationalEventTests(unittest.TestCase):
    def test_kind_follows_the_catalog_and_the_flight(self) -> None:
        self.assertEqual(competition_kind("ECNL Phoenix"), "showcase")
        self.assertEqual(competition_kind("ECNL Phoenix", "Bomba"), "showcase")
        self.assertEqual(competition_kind("ECNL Phoenix", "West Coast Super Cup"), "tournament")
        self.assertEqual(competition_kind("ECNL West Coast Super Cup"), "tournament")
        self.assertEqual(competition_kind("ECNL Playoffs", "Gold"), "playoff")
        self.assertEqual(national_event_text("ECNL Phoenix", "Bomba"), "ECNL Phoenix")
        self.assertEqual(national_event_text("ECNL Phoenix", "West Coast Super Cup"), "ECNL Phoenix · West Coast Super Cup")
        self.assertEqual(national_event_text("ECNL Playoffs", "Gold"), "ECNL Playoffs")

    def test_group_play_inside_a_showcase_stays_out_of_the_table(self) -> None:
        row = game_row_from_match(
            _match(),
            catalog_name="ECNL Phoenix",
            flight_name="Bomba",
            age="U16",
            gender="boys",
            fallback_tier="ECNL",
            city="Phoenix",
            state="AZ",
        )
        assert row is not None
        self.assertFalse(row["is_conference_game"])
        self.assertEqual(row["competition_kind"], "showcase")
        self.assertEqual(row["home_tier"], "ECNL-RL")
        self.assertEqual(row["event"], "ECNL Phoenix")
        cup = game_row_from_match(
            _match(1146637),
            catalog_name="ECNL Phoenix",
            flight_name="West Coast Super Cup",
            age="U17",
            gender="boys",
            fallback_tier="ECNL",
            city="Phoenix",
            state="AZ",
        )
        assert cup is not None
        self.assertEqual(cup["competition_kind"], "tournament")
        self.assertFalse(cup["is_conference_game"])
        playoff = game_row_from_match(
            _match(1146638),
            catalog_name="ECNL Playoffs",
            flight_name="Gold",
            age="U17",
            gender="boys",
            fallback_tier="ECNL",
            city="Richmond",
            state="VA",
        )
        assert playoff is not None
        self.assertEqual(playoff["competition_kind"], "playoff")
        self.assertFalse(playoff["is_conference_game"])

    def test_schedule_pages_use_the_current_season_paths(self) -> None:
        self.assertEqual(
            [page["url"] for page in SCHEDULE_PAGES],
            [
                "https://theecnl.com/sports/ecnl-boys/schedule/2026-27",
                "https://theecnl.com/sports/ecnl-girls/schedule/2026-27",
                "https://theecnl.com/sports/ecnl-regional-league-boys/schedule/2026-27",
                "https://theecnl.com/sports/ecnl-regional-league-girls/schedule/2026-27",
            ],
        )

    def test_schedule_page_keeps_feature_links_and_skips_conference_names(self) -> None:
        html = (FIXTURES / "national_schedule.html").read_text()
        rows = parse_schedule_page(html)
        assert rows is not None
        by_name = {row["name"]: row for row in rows}
        self.assertNotIn("ECNL Boys Florida 2026-27", by_name)
        self.assertTrue(is_league_conference_name("ECNL Boys Florida 2026-27"))
        phoenix = by_name["ECNL Phoenix"]
        self.assertEqual(phoenix["feature_url"], "https://theecnl.com/feature/ECNLB-PHX26")
        self.assertEqual(phoenix["start_date"], date(2026, 11, 20))
        self.assertEqual(phoenix["end_date"], date(2026, 11, 22))
        self.assertEqual((phoenix["city"], phoenix["state"]), ("Phoenix", "AZ"))
        playoffs = by_name["ECNL Playoffs"]
        self.assertIsNone(playoffs["feature_url"])
        self.assertEqual(playoffs["start_date"], date(2027, 6, 25))
        self.assertEqual(event_id_from_feature((FIXTURES / "national_feature.html").read_text()), 4429)
        self.assertIsNone(parse_schedule_page("<html><p>no schedule</p></html>"))

    def test_u12_division_is_skipped(self) -> None:
        payload = {
            "boysDivAndFlightList": [
                {"divisionName": "U12", "flightList": [{"flightID": 9, "flightName": "U12"}]},
                {"divisionName": "BU16", "flightList": [{"flightID": 10, "flightName": "Bomba"}]},
            ]
        }
        with redirect_stdout(io.StringIO()) as stdout:
            flights = flights_from_schedule(payload, "boys", 4429)
        self.assertEqual([flight["age_group"] for flight in flights], ["U16"])
        self.assertIn("National division skipped event=4429 division=U12", stdout.getvalue())

    def test_finished_national_event_is_left_alone_unless_full(self) -> None:
        today = date(2026, 12, 9)
        ended = date(2026, 12, 1)
        synced = datetime(2026, 11, 23, tzinfo=UTC)
        self.assertTrue(should_skip_game_download(end_date=ended, last_game_sync_at=synced, full_pass=False, today=today))
        self.assertFalse(should_skip_game_download(end_date=ended, last_game_sync_at=synced, full_pass=True, today=today))
        self.assertFalse(should_skip_game_download(end_date=ended, last_game_sync_at=None, full_pass=False, today=today))
        self.assertFalse(
            should_skip_game_download(end_date=today - timedelta(days=7), last_game_sync_at=synced, full_pass=False, today=today)
        )

    def test_catalog_without_an_id_is_stored_once(self) -> None:
        from app.ingestion.national_events import _upsert_catalog

        ensure_refresh_tables()
        parsed = {
            "name": "Probe National Playoffs",
            "feature_url": None,
            "start_date": date(2027, 6, 25),
            "end_date": date(2027, 7, 2),
            "city": "Richmond",
            "state": "VA",
            "venue_name": None,
        }
        try:
            with Session(engine) as session:
                _upsert_catalog(session, org_id=12, gender="boys", parsed=parsed, source_event_id=None)
                session.commit()
                _upsert_catalog(session, org_id=12, gender="boys", parsed=parsed, source_event_id=None)
                session.commit()
                rows = list(
                    session.scalars(select(LeagueEvent).where(LeagueEvent.name == "Probe National Playoffs")).all()
                )
                self.assertEqual(len(rows), 1)
                self.assertIsNone(rows[0].source_event_id)
                self.assertEqual(rows[0].kind, "playoff")
                _upsert_catalog(session, org_id=12, gender="boys", parsed=parsed, source_event_id=88004429)
                session.commit()
                session.refresh(rows[0])
                self.assertEqual(rows[0].source_event_id, 88004429)
        finally:
            with Session(engine) as session:
                session.execute(delete(LeagueEvent).where(LeagueEvent.name == "Probe National Playoffs"))
                session.commit()

    def test_same_source_event_id_in_one_session_updates_the_pending_row(self) -> None:
        from app.ingestion.national_events import _upsert_catalog

        ensure_refresh_tables()
        source_event_id = 88004414
        boys = {
            "name": "Probe Shared New Jersey",
            "feature_url": "https://theecnl.com/feature/PROBE-NJ",
            "start_date": date(2026, 8, 21),
            "end_date": date(2026, 8, 23),
            "city": "Wayne",
            "state": "NJ",
            "venue_name": "Probe Complex",
        }
        girls = {
            **boys,
            "name": "Probe Shared New Jersey Girls",
        }
        try:
            with Session(engine) as session:
                first = _upsert_catalog(
                    session, org_id=12, gender="boys", parsed=boys, source_event_id=source_event_id
                )
                second = _upsert_catalog(
                    session, org_id=9, gender="girls", parsed=girls, source_event_id=source_event_id
                )
                session.commit()
                rows = list(
                    session.scalars(select(LeagueEvent).where(LeagueEvent.source_event_id == source_event_id)).all()
                )
            self.assertIs(first, second)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].org_id, 12)
            self.assertEqual(rows[0].gender, "boys")
            self.assertEqual(rows[0].name, "Probe Shared New Jersey")
        finally:
            with Session(engine) as session:
                session.execute(delete(LeagueEvent).where(LeagueEvent.source_event_id == source_event_id))
                session.commit()


if __name__ == "__main__":
    unittest.main()
