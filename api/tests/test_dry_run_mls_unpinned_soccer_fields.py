"""Dry run for MLS fields that have no pin. No production calls."""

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

from app.locations import make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import SoccerComplexHit

API = Path(__file__).resolve().parents[1]
SCRIPT_PATH = API / "scripts" / "dry_run_mls_unpinned_soccer_fields.py"
FAKE_KEY = "unit-test-google-maps-key-not-a-secret"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


script = _load(SCRIPT_PATH, "dry_run_mls_unpinned_soccer_fields")


def _hit(name: str, state: str, *, address: str, city: str) -> SoccerComplexHit:
    return SoccerComplexHit(
        name=name,
        formatted_address=address,
        latitude=27.9506,
        longitude=-82.4572,
        place_id=None,
        kind="venue",
        state=state,
        city=city,
    )


class SourceGuardTests(unittest.TestCase):
    def test_the_key_stays_in_the_environment_and_teams_stay_alone(self) -> None:
        source = SCRIPT_PATH.read_text(encoding="utf-8")
        self.assertIn("maps_api_key", source)
        self.assertNotIn('os.environ.get("NEXT_PUBLIC_', source)
        self.assertNotIn('os.environ.get("EXPO_PUBLIC_', source)
        self.assertNotIn('os.environ["GOOGLE_MAPS_API_KEY"]', source)
        self.assertNotIn(FAKE_KEY, source)
        self.assertNotIn("list_teams", source)
        self.assertNotIn("routers.teams", source)
        self.assertNotIn("ScheduleGame.city =", source)
        self.assertNotIn("ScheduleGame.state =", source)
        self.assertNotIn("game.city =", source)
        self.assertNotIn("game.state =", source)
        self.assertIn("--apply", source)
        self.assertIn("soccer fields", source)


class QueryTests(unittest.TestCase):
    def test_the_two_queries(self) -> None:
        self.assertEqual(script.soccer_fields_query("Open Meadow", ""), "Open Meadow soccer fields")
        self.assertEqual(script.soccer_fields_query("City Park", "Tampa"), "City Park soccer fields Tampa")
        self.assertNotIn("FL", script.soccer_fields_query("City Park", "Tampa"))

    def test_a_city_hit_stays_only_when_the_state_matches(self) -> None:
        target = script.ComplexTarget(
            venue_key=make_venue_key("City Park", "Tampa", "FL"),
            name="City Park",
            city="Tampa",
            state="FL",
            game_count=1,
        )
        kept = script.record(
            target,
            _hit("City Park", "Florida", address="City Park, Tampa, Florida", city="Tampa"),
            query="City Park soccer fields Tampa",
        )
        self.assertEqual(kept["latitude"], 27.9506)
        self.assertFalse(kept["skipped"])
        dropped = script.record(
            target,
            _hit("City Park", "GA", address="City Park, Atlanta, GA", city="Atlanta"),
            query="City Park soccer fields Tampa",
        )
        self.assertIsNone(dropped["latitude"])
        self.assertEqual(dropped["skip_reason"], "different state")
        missing = script.record(
            target,
            _hit("City Park", "", address="City Park", city="Tampa"),
            query="City Park soccer fields Tampa",
        )
        self.assertEqual(missing["skip_reason"], "no state")

    def test_no_city_and_no_state_keeps_the_top_result(self) -> None:
        target = script.ComplexTarget(
            venue_key=make_venue_key("Open Meadow", "", ""),
            name="Open Meadow",
            city="",
            state="",
            game_count=2,
        )
        row = script.record(
            target,
            _hit("Meadow Fields", "TX", address="Meadow Fields, Austin, TX", city="Austin"),
            query="Open Meadow soccer fields",
        )
        self.assertEqual(row["query"], "Open Meadow soccer fields")
        self.assertEqual(row["latitude"], 27.9506)
        self.assertFalse(row["skipped"])
        self.assertNotIn("skip_reason", row)


class DryRunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine("sqlite://")
        ScheduleTeam.__table__.create(self.engine)
        ScheduleGame.__table__.create(self.engine)
        VenueFieldPoint.__table__.create(self.engine)
        self._previous_key = os.environ.get("GOOGLE_MAPS_API_KEY")
        os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            mls_home = ScheduleTeam(
                name="Probe Unpinned Home",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Unpinned",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            mls_away = ScheduleTeam(
                name="Probe Unpinned Away",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Unpinned",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            ecnl_home = ScheduleTeam(
                name="Probe Unpinned ECNL Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe Unpinned",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            ecnl_away = ScheduleTeam(
                name="Probe Unpinned ECNL Away",
                age_group="U14",
                tier="ECNL",
                conference="Probe Unpinned",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add_all([mls_home, mls_away, ecnl_home, ecnl_away])
            session.flush()
            session.add_all(
                [
                    self._game(mls_home, mls_away, "City Park", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Wrong State Park", "mls-assist", "Austin", "TX", kick),
                    self._game(mls_home, mls_away, "Open Meadow", "mls-assist", "", "", kick),
                    self._game(mls_home, mls_away, "Open Meadow", "mls-assist", "", "", kick),
                    self._game(mls_home, mls_away, "State Only Park", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "Mixed Park", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "Mixed Park", "mls-assist", "", "GA", kick),
                    self._game(mls_home, mls_away, "Pinned Park", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Miss Park", "mls-assist", "Orlando", "FL", kick),
                    self._game(mls_home, mls_away, "Pinned Meadow", "mls-assist", "", "", kick),
                    self._game(mls_home, mls_away, "TBD", "mls-assist", "Tampa", "FL", kick),
                    self._game(ecnl_home, ecnl_away, "ECNL Park", "athleteone", "Tampa", "FL", kick),
                ]
            )
            session.add_all(
                [
                    self._pin("Pinned Park", "Tampa", "FL", 30.1, -81.5, "manual", "found", kick),
                    self._pin("Miss Park", "Orlando", "FL", None, None, "miss", "miss", kick),
                    self._pin("Pinned Meadow", "", "", 27.2, -82.2, "manual", "found", kick),
                ]
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / "mls-unpinned-soccer-fields-test.json"
        if self.snapshot.exists():
            self.snapshot.unlink()

    def tearDown(self) -> None:
        if self._previous_key is None:
            os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        else:
            os.environ["GOOGLE_MAPS_API_KEY"] = self._previous_key
        if self.snapshot.exists():
            self.snapshot.unlink()
        self.engine.dispose()

    def _game(
        self,
        home: ScheduleTeam,
        away: ScheduleTeam,
        venue: str,
        source: str,
        city: str,
        state: str,
        kickoff: datetime,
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
            home_score=2,
            away_score=1,
            is_conference_game=True,
            competition_kind="conference",
            source=source,
            field_name="Keep Me",
        )

    def _pin(
        self,
        name: str,
        city: str,
        state: str,
        latitude: float | None,
        longitude: float | None,
        pin_rule: str,
        status: str,
        fetched_at: datetime,
    ) -> VenueFieldPoint:
        return VenueFieldPoint(
            venue_key=make_venue_key(name, city, state),
            venue_name=name,
            city=city,
            state=state,
            status=status,
            latitude=latitude,
            longitude=longitude,
            geocode_kind=pin_rule,
            pin_rule=pin_rule,
            fetched_at=fetched_at,
        )

    def _games(self, session: Session) -> list[tuple]:
        return list(
            session.execute(
                select(
                    ScheduleGame.id,
                    ScheduleGame.venue_name,
                    ScheduleGame.field_name,
                    ScheduleGame.city,
                    ScheduleGame.state,
                    ScheduleGame.home_score,
                    ScheduleGame.away_score,
                    ScheduleGame.source,
                ).order_by(ScheduleGame.id)
            ).all()
        )

    def _pins(self, session: Session) -> list[tuple]:
        return list(
            session.execute(
                select(
                    VenueFieldPoint.venue_key,
                    VenueFieldPoint.city,
                    VenueFieldPoint.state,
                    VenueFieldPoint.latitude,
                    VenueFieldPoint.longitude,
                    VenueFieldPoint.pin_rule,
                    VenueFieldPoint.status,
                ).order_by(VenueFieldPoint.venue_key)
            ).all()
        )

    def _stored(self) -> tuple[list[tuple], list[tuple]]:
        with Session(self.engine) as session:
            return self._games(session), self._pins(session)

    def _fake_lookup(self, text: str, *args, **kwargs):
        self.assertEqual(args, ())
        self.assertEqual(kwargs, {})
        self.assertNotIn(FAKE_KEY, text)
        if text == "City Park soccer fields Tampa":
            return _hit("City Park", "FL", address="City Park, Tampa, FL", city="Tampa")
        if text == "Wrong State Park soccer fields Austin":
            return _hit("Wrong State Park", "GA", address="Wrong State Park, Atlanta, GA", city="Atlanta")
        if text == "Open Meadow soccer fields":
            return _hit("Meadow Fields", "TX", address="Meadow Fields, Austin, TX", city="Austin")
        raise AssertionError(text)

    def test_only_unpinned_fields_are_searched(self) -> None:
        with Session(self.engine) as session:
            names = {row.name for row in script.load_targets(session)}
        self.assertEqual(names, {"City Park", "Wrong State Park", "Open Meadow"})

    def test_dry_run_writes_no_pins_and_skips_fields_that_have_one(self) -> None:
        before_games, before_pins = self._stored()
        calls: list[str] = []

        def fake(text: str, *args, **kwargs):
            calls.append(text)
            return self._fake_lookup(text, *args, **kwargs)

        with (
            patch.object(script, "lookup_places_text", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        self.assertEqual(
            calls,
            [
                "City Park soccer fields Tampa",
                "Open Meadow soccer fields",
                "Wrong State Park soccer fields Austin",
            ],
        )
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        text = self.snapshot.read_text(encoding="utf-8")
        self.assertNotIn(FAKE_KEY, text)
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["writes_pins"])
        by_name = {row["name"]: row for row in payload["complexes"]}
        self.assertEqual(set(by_name), {"City Park", "Open Meadow", "Wrong State Park"})
        self.assertEqual(by_name["City Park"]["latitude"], 27.9506)
        self.assertFalse(by_name["City Park"]["skipped"])
        self.assertEqual(by_name["Open Meadow"]["query"], "Open Meadow soccer fields")
        self.assertEqual(by_name["Open Meadow"]["stored_city"], "")
        self.assertEqual(by_name["Open Meadow"]["stored_state"], "")
        self.assertEqual(by_name["Open Meadow"]["latitude"], 27.9506)
        self.assertEqual(by_name["Wrong State Park"]["skip_reason"], "different state")
        self.assertIsNone(by_name["Wrong State Park"]["latitude"])
        self.assertNotIn("Pinned Park", by_name)
        self.assertNotIn("Miss Park", by_name)
        self.assertNotIn("Pinned Meadow", by_name)
        self.assertNotIn("State Only Park", by_name)
        self.assertNotIn("Mixed Park", by_name)
        self.assertNotIn("ECNL Park", by_name)
        self.assertNotIn("TBD", by_name)

    def test_missing_key_does_not_open_the_database(self) -> None:
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        with patch.object(script, "SessionLocal", side_effect=AssertionError("db")):
            with patch("sys.stdout"):
                self.assertEqual(script.main([]), 1)

    def test_apply_saves_kept_results_and_leaves_existing_pins(self) -> None:
        before_games, before_pins = self._stored()
        with (
            patch.object(script, "lookup_places_text", side_effect=self._fake_lookup),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with (
            patch.object(script, "lookup_places_text", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(len(pins), len(before_pins) + 2)
        city_game = next(row for row in games if row[1] == "City Park")
        self.assertEqual(city_game[3], "Tampa")
        self.assertEqual(city_game[4], "FL")
        self.assertEqual(city_game[2], "Keep Me")
        meadow_game = next(row for row in games if row[1] == "Open Meadow")
        self.assertEqual(meadow_game[3], "")
        self.assertEqual(meadow_game[4], "")
        with Session(self.engine) as session:
            city = session.get(VenueFieldPoint, make_venue_key("City Park", "Tampa", "FL"))
            meadow = session.get(VenueFieldPoint, make_venue_key("Open Meadow", "", ""))
            wrong = session.get(VenueFieldPoint, make_venue_key("Wrong State Park", "Austin", "TX"))
            pinned = session.get(VenueFieldPoint, make_venue_key("Pinned Park", "Tampa", "FL"))
            miss = session.get(VenueFieldPoint, make_venue_key("Miss Park", "Orlando", "FL"))
            pinned_meadow = session.get(VenueFieldPoint, make_venue_key("Pinned Meadow", "", ""))
            assert city is not None and meadow is not None and pinned is not None
            assert miss is not None and pinned_meadow is not None
            self.assertIsNone(wrong)
            self.assertEqual(city.pin_rule, "manual")
            self.assertEqual(city.status, "found")
            self.assertEqual(city.city, "Tampa")
            self.assertEqual(city.state, "FL")
            self.assertEqual(city.latitude, 27.9506)
            self.assertEqual(city.longitude, -82.4572)
            self.assertIsNone(city.provider)
            self.assertEqual(meadow.pin_rule, "manual")
            self.assertEqual(meadow.city, "")
            self.assertEqual(meadow.state, "")
            self.assertEqual(meadow.latitude, 27.9506)
            self.assertEqual(pinned.latitude, 30.1)
            self.assertEqual(pinned.longitude, -81.5)
            self.assertEqual(pinned.pin_rule, "manual")
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)
            self.assertEqual(miss.pin_rule, "miss")
            self.assertEqual(pinned_meadow.latitude, 27.2)
            self.assertEqual(pinned_meadow.pin_rule, "manual")
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "ECNL Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.home_score, 2)

    def test_apply_does_not_replace_a_pin_added_after_the_dry_run(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("City Park", "Tampa", "FL"),
                            "name": "City Park",
                            "stored_city": "Tampa",
                            "stored_state": "FL",
                            "top_hit_name": "City Park",
                            "formatted_address": "City Park, Tampa, FL",
                            "hit_city": "Tampa",
                            "hit_state": "FL",
                            "latitude": 27.9506,
                            "longitude": -82.4572,
                            "skipped": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            session.add(self._pin("City Park", "Tampa", "FL", 28.1, -81.1, "admin", "found", kick))
            session.commit()
        before_games, before_pins = self._stored()
        with (
            patch.object(script, "lookup_places_text", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        with Session(self.engine) as session:
            pin = session.get(VenueFieldPoint, make_venue_key("City Park", "Tampa", "FL"))
            assert pin is not None
            self.assertEqual(pin.latitude, 28.1)
            self.assertEqual(pin.longitude, -81.1)
            self.assertEqual(pin.pin_rule, "admin")

    def test_apply_drops_a_state_mismatch_even_when_coordinates_are_present(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("Wrong State Park", "Austin", "TX"),
                            "name": "Wrong State Park",
                            "stored_city": "Austin",
                            "stored_state": "TX",
                            "hit_state": "GA",
                            "latitude": 33.7,
                            "longitude": -84.4,
                            "skipped": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        before_games, before_pins = self._stored()
        with patch("sys.stdout"):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Wrong State Park", "Austin", "TX")))

    def test_a_partial_snapshot_is_not_applied(self) -> None:
        self.snapshot.write_text(json.dumps({"complete": False, "complexes": []}), encoding="utf-8")
        before_games, before_pins = self._stored()
        with Session(self.engine) as session:
            with self.assertRaises(SystemExit) as caught:
                script.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)

    def test_apply_flag_does_not_call_places(self) -> None:
        seen: dict[str, object] = {}

        def fake_apply(session: Session, snapshot_path: Path) -> int:
            seen["path"] = snapshot_path
            return 0

        class _Session:
            def close(self) -> None:
                seen["closed"] = True

        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        try:
            with (
                patch.object(script, "apply_snapshot", side_effect=fake_apply),
                patch.object(script, "dry_run", side_effect=AssertionError("lookup")),
                patch.object(script, "lookup_places_text", side_effect=AssertionError("places")),
                patch.object(script, "SessionLocal", return_value=_Session()),
            ):
                self.assertEqual(script.main(["--apply"]), 0)
        finally:
            os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        self.assertEqual(seen["path"], script.SNAPSHOT)
        self.assertEqual(script.SNAPSHOT.name, "mls-unpinned-soccer-fields.json")
        self.assertTrue(seen["closed"])

    def test_apply_rolls_back_when_a_game_row_changes(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("City Park", "Tampa", "FL"),
                            "name": "City Park",
                            "hit_state": "FL",
                            "latitude": 27.9506,
                            "longitude": -82.4572,
                            "skipped": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        calls = {"n": 0}
        real_rows = script._game_rows

        def changed(session: Session):
            calls["n"] += 1
            rows = real_rows(session)
            if calls["n"] >= 2:
                return [*rows, ("changed",)]
            return rows

        before_games, before_pins = self._stored()
        with patch.object(script, "_game_rows", side_effect=changed):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("Nothing was saved", str(caught.exception))
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("City Park", "Tampa", "FL")))
            game = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "City Park")).one()
            self.assertEqual(game.city, "Tampa")
            self.assertEqual(game.state, "FL")


if __name__ == "__main__":
    unittest.main()
