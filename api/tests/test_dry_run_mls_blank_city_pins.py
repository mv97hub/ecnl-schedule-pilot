"""Dry-run lookups for MLS complexes with a blank city. Geoapify stays mocked."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("POSTGRES_USER", "ecnl")
os.environ.setdefault("POSTGRES_PASSWORD", "ecnl")
os.environ.setdefault("POSTGRES_HOST", "127.0.0.1")
os.environ.setdefault("POSTGRES_PORT", "5432")
os.environ.setdefault("POSTGRES_DB", "ecnl")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import places
from app.locations import make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import PlacesUnavailable, SoccerHomeTeamHit, lookup_soccer_home_team, soccer_home_team_query

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dry_run_mls_blank_city_pins.py"
FAKE_KEY = "unit-test-geoapify-key-not-a-secret"


def _load_script():
    spec = importlib.util.spec_from_file_location("dry_run_mls_blank_city_pins", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _hit(
    name: str = "Probe Open Soccer Complex",
    city: str = "Tampa",
    state: str = "FL",
) -> SoccerHomeTeamHit:
    return SoccerHomeTeamHit(
        name=name,
        formatted_address="100 Kickoff Way, Tampa, FL 33601, United States",
        city=city,
        state=state,
        latitude=27.9506,
        longitude=-82.4572,
        place_id="a1b2c3d4e5f67890",
        kind="venue",
    )


class HomeTeamQueryTests(unittest.TestCase):
    def setUp(self) -> None:
        places._CITY_POINTS.clear()
        places._STATE_POINTS.clear()

    def test_text_is_the_complex_home_team_and_soccer_biased_to_the_state(self) -> None:
        seen: list[tuple[str, str, object]] = []

        def fake(text: str, limit: str, bias=None):
            seen.append((text, limit, bias))
            if text == "florida":
                return [
                    {
                        "state_code": "FL",
                        "state": "Florida",
                        "result_type": "state",
                        "lat": 27.8,
                        "lon": -81.7,
                        "formatted": "Florida, United States",
                    }
                ]
            return [
                {
                    "name": "Wrong State Park",
                    "lat": 33.7,
                    "lon": -84.4,
                    "formatted": "1 Other Road, Atlanta, GA, United States",
                    "state": "Georgia",
                    "city": "Atlanta",
                    "result_type": "amenity",
                },
                {
                    "name": "Later Florida Park",
                    "lat": 27.95,
                    "lon": -82.45,
                    "formatted": "100 Kickoff Way, Tampa, FL 33601, United States",
                    "state_code": "FL",
                    "city": "Tampa",
                    "result_type": "amenity",
                },
            ]

        with patch("app.places._geocode_rows", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            hit = lookup_soccer_home_team("Probe Open Park", "Probe Dry Home", "FL")
        self.assertEqual(seen[0][0], "florida")
        self.assertEqual(seen[1][0], "Probe Open Park, Probe Dry Home, soccer")
        self.assertEqual(seen[1][0], soccer_home_team_query("Probe Open Park", "Probe Dry Home"))
        self.assertNotIn("Tampa", seen[1][0])
        self.assertNotIn("FL", seen[1][0])
        self.assertEqual(seen[1][1], "1")
        self.assertEqual(seen[1][2], (27.8, -81.7))
        assert hit is not None
        self.assertEqual(hit.name, "Wrong State Park")
        self.assertEqual(hit.state, "Georgia")
        self.assertEqual(hit.city, "Atlanta")

    def test_a_blank_state_is_not_biased_and_the_city_is_not_parsed_from_the_address(self) -> None:
        seen: list[tuple[str, str, object]] = []

        def fake(text: str, limit: str, bias=None):
            seen.append((text, limit, bias))
            return [
                {
                    "name": "Probe Open Soccer Complex",
                    "lat": 27.9506,
                    "lon": -82.4572,
                    "formatted": "100 Kickoff Way, Tampa, FL 33601, United States",
                    "state_code": "FL",
                    "result_type": "amenity",
                }
            ]

        with patch("app.places._geocode_rows", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            hit = lookup_soccer_home_team("Probe Open Park", "Probe Dry Home", "")
        self.assertEqual(seen, [("Probe Open Park, Probe Dry Home, soccer", "1", None)])
        assert hit is not None
        self.assertEqual(hit.city, "")
        self.assertEqual(hit.state, "FL")
        self.assertEqual(hit.formatted_address, "100 Kickoff Way, Tampa, FL 33601, United States")

    def test_an_unusable_top_row_is_a_miss(self) -> None:
        def fake(text: str, limit: str, bias=None):
            return [
                {"name": "Nope", "formatted": "100 Kickoff Way, Tampa, FL, United States", "city": "Tampa"},
                {
                    "name": "Later Park",
                    "lat": 27.95,
                    "lon": -82.45,
                    "formatted": "Later Park, Tampa, FL, United States",
                    "city": "Tampa",
                    "state_code": "FL",
                },
            ]

        with patch("app.places._geocode_rows", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            self.assertIsNone(lookup_soccer_home_team("Probe Open Park", "Probe Dry Home", ""))


class DryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        ScheduleTeam.__table__.create(self.engine)
        ScheduleGame.__table__.create(self.engine)
        VenueFieldPoint.__table__.create(self.engine)
        self._previous_key = os.environ.get("GEOAPIFY_API_KEY")
        os.environ["GEOAPIFY_API_KEY"] = FAKE_KEY
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            home = self._team(session, "Probe Dry Home")
            alpha = self._team(session, "Probe Alpha")
            zeta = self._team(session, "Probe Zeta")
            other = self._team(session, "Probe Other Home")
            away = self._team(session, "Probe Dry Away")
            ecnl_home = self._team(session, "Probe Dry ECNL Home", tier="ECNL", source="athleteone")
            ecnl_away = self._team(session, "Probe Dry ECNL Away", tier="ECNL", source="athleteone")
            session.flush()
            field_one = self._game(home, away, "Probe Open Park - Field 1", "mls-assist", "   ", "fl", kick, 2, 1)
            field_one.field_name = "Keep Me"
            field_one.home_penalty_score = 5
            field_one.away_penalty_score = 4
            field_one.venue_lat = 1.25
            field_one.field_surface = "Turf"
            field_two = self._game(home, away, "Probe Open Park - Field 2", "mls-assist", "", "FL", kick, 3, 0)
            ecnl = self._game(ecnl_home, ecnl_away, "Probe Open Park - Field 1", "athleteone", "", "", kick, 4, 4)
            ecnl.field_name = "Keep Me"
            session.add_all(
                [
                    field_one,
                    field_two,
                    ecnl,
                    self._game(home, away, "TBD", "mls-assist", "", "", kick, 0, 0),
                    self._game(home, away, "Probe City Park", "mls-assist", "Tampa", "FL", kick, 1, 0),
                    self._game(alpha, away, "Probe Tie Park", "mls-assist", "", "", kick, 1, 1),
                    self._game(zeta, away, "Probe Tie Park", "mls-assist", "", "", kick, 2, 2),
                    self._game(other, away, "Probe Station - 12", "mls-assist", "", "", kick, 1, 0),
                    self._game(other, away, "Probe Station", "mls-assist", "", "", kick, 0, 1),
                    self._game(other, away, "Probe Academy Field - 11", "mls-assist", "", "", kick, 3, 1),
                    self._game(other, away, "Probe Academy Field", "mls-assist", "", "", kick, 1, 3, field_name="11"),
                    self._game(other, away, "Probe Mix Park", "mls-assist", "", "GA", kick, 2, 0),
                    self._game(other, away, "Probe Mix Park", "mls-assist", "", "FL", kick, 0, 2),
                    self._game(ecnl_home, ecnl_away, "Probe ECNL Only Park", "athleteone", "", "", kick, 6, 1),
                ]
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / "mls-blank-city-home-team-test.json"
        if self.snapshot.exists():
            self.snapshot.unlink()

    def tearDown(self) -> None:
        if self._previous_key is None:
            os.environ.pop("GEOAPIFY_API_KEY", None)
        else:
            os.environ["GEOAPIFY_API_KEY"] = self._previous_key
        if self.snapshot.exists():
            self.snapshot.unlink()
        self.engine.dispose()

    def _team(self, session: Session, name: str, tier: str = "MLS-NEXT", source: str = "mls-assist") -> ScheduleTeam:
        team = ScheduleTeam(
            name=name,
            age_group="U13",
            tier=tier,
            conference="Probe Dry",
            city="Tampa",
            state="FL",
            gender="boys",
            source=source,
        )
        session.add(team)
        return team

    def _game(
        self,
        home: ScheduleTeam,
        away: ScheduleTeam,
        venue: str,
        source: str,
        city: str,
        state: str,
        kickoff: datetime,
        home_score: int,
        away_score: int,
        field_name: str | None = None,
    ) -> ScheduleGame:
        return ScheduleGame(
            home_team_id=home.id,
            away_team_id=away.id,
            starts_at=kickoff,
            venue_name=venue,
            city=city,
            state=state,
            timezone="America/New_York",
            status="SCHEDULED",
            home_score=home_score,
            away_score=away_score,
            is_conference_game=True,
            competition_kind="conference",
            source=source,
            field_name=field_name,
        )

    def _stored(self, session: Session, venue: str, source: str) -> list[tuple]:
        rows = session.scalars(
            select(ScheduleGame).where(ScheduleGame.venue_name == venue, ScheduleGame.source == source).order_by(ScheduleGame.id)
        ).all()
        return [
            (
                game.venue_name,
                game.field_name,
                game.city,
                game.state,
                game.home_score,
                game.away_score,
                game.home_penalty_score,
                game.away_penalty_score,
                game.venue_lat,
                game.field_surface,
            )
            for game in rows
        ]

    def test_selection_uses_the_blank_city_group_and_the_home_team(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake(name: str, home_team: str, state: str):
            calls.append((name, home_team, state))
            return None

        with (
            patch.object(script, "lookup_soccer_home_team", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(
            calls,
            [
                ("Probe Academy Field", "Probe Other Home", ""),
                ("Probe Mix Park", "Probe Other Home", ""),
                ("Probe Open Park", "Probe Dry Home", "FL"),
                ("Probe Station", "Probe Other Home", ""),
                ("Probe Station - 12", "Probe Other Home", ""),
                ("Probe Tie Park", "Probe Alpha", ""),
            ],
        )
        printed = "".join(lines)
        self.assertIn("Probe Open Park\tProbe Dry Home\t2\t", printed)
        self.assertIn("Probe Tie Park\tProbe Alpha\t2\t", printed)
        self.assertNotIn("Probe Zeta", printed)
        self.assertNotIn("Probe City Park", printed)
        self.assertNotIn("Probe ECNL Only Park", printed)
        self.assertNotIn("\tTBD\t", printed)
        self.assertNotIn(FAKE_KEY, printed)
        payload = json.loads(self.snapshot.read_text())
        self.assertEqual(payload["provider"], "geoapify")
        self.assertEqual(payload["counts"]["candidates"], 6)
        self.assertEqual(payload["counts"]["misses"], 6)
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text())
        open_row = next(row for row in payload["complexes"] if row["name"] == "Probe Open Park")
        self.assertEqual(open_row["query"], "Probe Open Park, Probe Dry Home, soccer")
        self.assertTrue(open_row["state_check"])
        self.assertEqual(open_row["complex_state"], "FL")
        tie_row = next(row for row in payload["complexes"] if row["name"] == "Probe Tie Park")
        self.assertFalse(tie_row["state_check"])
        self.assertEqual(tie_row["complex_state"], "")

    def test_a_shared_state_skips_a_different_state_and_apply_does_not_write_it(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Open Park":
                return _hit(state="GA", city="Atlanta")
            return None

        with (
            patch.object(script, "lookup_soccer_home_team", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                before = self._stored(session, "Probe Open Park - Field 1", "mls-assist")
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        printed = "".join(lines)
        self.assertIn("skipped", printed)
        self.assertIn("GA", printed)
        row = next(item for item in json.loads(self.snapshot.read_text())["complexes"] if item["name"] == "Probe Open Park")
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "GA")
        self.assertIsNone(row["latitude"])
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist"), before)
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "", "FL")))

    def test_a_hit_with_no_state_is_skipped_when_the_complex_has_one(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Open Park":
                return _hit(state="")
            return None

        with (
            patch.object(script, "lookup_soccer_home_team", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertIn("skipped", "".join(lines))
        row = next(item for item in json.loads(self.snapshot.read_text())["complexes"] if item["name"] == "Probe Open Park")
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "")
        self.assertIsNone(row["latitude"])

    def test_apply_saves_a_manual_pin_and_writes_city_and_state_on_the_mls_group(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Open Park":
                return _hit()
            return None

        with patch.object(script, "lookup_soccer_home_team", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with patch.object(script, "lookup_soccer_home_team", side_effect=AssertionError("geocode")), patch(
            "app.places._get", side_effect=AssertionError("geocode")
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
                assert pin is not None
                self.assertEqual(pin.pin_rule, "manual")
                self.assertEqual(pin.geocode_kind, "manual")
                self.assertEqual(pin.status, "found")
                self.assertIsNone(pin.provider)
                self.assertIsNone(pin.place_id)
                self.assertIsNone(pin.formatted_address)
                self.assertEqual(pin.latitude, 27.9506)
                self.assertEqual(pin.longitude, -82.4572)
                self.assertEqual(pin.city, "Tampa")
                self.assertEqual(pin.state, "FL")
                self.assertEqual(
                    self._stored(session, "Probe Open Park - Field 1", "mls-assist"),
                    [("Probe Open Park - Field 1", "Keep Me", "Tampa", "FL", 2, 1, 5, 4, 1.25, "Turf")],
                )
                self.assertEqual(self._stored(session, "Probe Open Park - Field 2", "mls-assist")[0][:4], ("Probe Open Park - Field 2", None, "Tampa", "FL"))
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "athleteone")[0][2:4], ("", ""))
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "athleteone")[0][1], "Keep Me")
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "athleteone")[0][4:6], (4, 4))
                self.assertEqual(self._stored(session, "Probe ECNL Only Park", "athleteone")[0][0], "Probe ECNL Only Park")
                self.assertEqual(self._stored(session, "Probe ECNL Only Park", "athleteone")[0][2:6], ("", "", 6, 1))
                self.assertEqual(self._stored(session, "Probe Tie Park", "mls-assist")[0][2:4], ("", ""))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Tie Park", "Tampa", "FL")))

    def test_a_hit_with_no_city_saves_the_pin_and_leaves_games_alone(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Open Park":
                return _hit(city="")
            return None

        with patch.object(script, "lookup_soccer_home_team", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "", "FL"))
                assert pin is not None
                self.assertEqual(pin.pin_rule, "manual")
                self.assertEqual(pin.city, "")
                self.assertEqual(pin.state, "FL")
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2:4], ("   ", "fl"))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_a_full_state_name_matches_and_a_non_code_leaves_the_game_state_blank(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Open Park":
                return _hit(state="Florida")
            return None

        with patch.object(script, "lookup_soccer_home_team", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        row = next(item for item in json.loads(self.snapshot.read_text())["complexes"] if item["name"] == "Probe Open Park")
        self.assertFalse(row["skipped"])
        self.assertEqual(row["hit_state"], "Florida")
        self.assertEqual(row["city"], "Tampa")
        self.assertEqual(row["state"], "")
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", ""))
                assert pin is not None
                self.assertEqual(pin.state, "")
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2:4], ("Tampa", ""))
                self.assertEqual(self._stored(session, "Probe Open Park - Field 2", "mls-assist")[0][2:4], ("Tampa", ""))

    def test_no_shared_state_keeps_the_hit_and_writes_its_city(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Tie Park":
                self.assertEqual(state, "")
                return _hit(name="Tie Park Soccer", city="Orlando", state="FL")
            return None

        with patch.object(script, "lookup_soccer_home_team", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                pin = session.get(VenueFieldPoint, make_venue_key("Probe Tie Park", "Orlando", "FL"))
                assert pin is not None
                self.assertEqual(pin.pin_rule, "manual")
                stored = self._stored(session, "Probe Tie Park", "mls-assist")
                self.assertEqual([row[2:4] for row in stored], [("Orlando", "FL"), ("Orlando", "FL")])
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2], "   ")

    def test_apply_skips_a_pin_added_after_the_dry_run(self) -> None:
        def fake(name: str, home_team: str, state: str):
            if name == "Probe Open Park":
                return _hit()
            return None

        with patch.object(script, "lookup_soccer_home_team", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with Session(self.engine) as session:
            session.add(
                VenueFieldPoint(
                    venue_key=make_venue_key("Probe Open Park", "", "FL"),
                    venue_name="Probe Open Park",
                    city="",
                    state="FL",
                    status="miss",
                    pin_rule="miss",
                    fetched_at=datetime(2026, 9, 2, tzinfo=UTC),
                )
            )
            session.commit()
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "", "FL"))
                assert pin is not None
                self.assertEqual(pin.status, "miss")
                self.assertEqual(pin.pin_rule, "miss")
                self.assertIsNone(pin.latitude)
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2:4], ("   ", "fl"))

    def test_apply_never_writes_a_skipped_hit_that_has_coordinates(self) -> None:
        payload = {
            "complete": True,
            "complexes": [
                {
                    "name": "Probe Open Park",
                    "venue_key": make_venue_key("Probe Open Park", "", "FL"),
                    "complex_state": "FL",
                    "state_check": True,
                    "city": "Atlanta",
                    "state": "GA",
                    "hit_state": "GA",
                    "latitude": 33.7,
                    "longitude": -84.4,
                    "skipped": True,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Atlanta", "GA")))
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2:4], ("   ", "fl"))

    def test_lookup_failure_writes_no_snapshot_and_no_pin(self) -> None:
        def explode(name: str, home_team: str, state: str):
            raise PlacesUnavailable()

        with patch.object(script, "lookup_soccer_home_team", side_effect=explode), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 1)
        self.assertFalse(self.snapshot.exists())
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(VenueFieldPoint.venue_key)))

    def test_incomplete_snapshot_writes_nothing(self) -> None:
        self.snapshot.write_text(json.dumps({"complete": False, "complexes": []}), encoding="utf-8")
        with Session(self.engine) as session:
            before = self._stored(session, "Probe Open Park - Field 1", "mls-assist")
            with self.assertRaises(SystemExit):
                script.apply_snapshot(session, self.snapshot)
            self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist"), before)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))


if __name__ == "__main__":
    unittest.main()
