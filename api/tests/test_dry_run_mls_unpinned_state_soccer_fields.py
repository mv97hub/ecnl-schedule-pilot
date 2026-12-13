"""Dry run for unpinned MLS fields with a blank city and a stored state."""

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
SCRIPT_PATH = API / "scripts" / "dry_run_mls_unpinned_state_soccer_fields.py"
FAKE_KEY = "unit-test-google-maps-key-not-a-secret"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


script = _load(SCRIPT_PATH, "dry_run_mls_unpinned_state_soccer_fields")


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
    def test_the_query_is_the_name_soccer_fields_and_the_stored_state(self) -> None:
        self.assertEqual(script.soccer_fields_query("State Only Park", "FL"), "State Only Park soccer fields FL")
        self.assertNotIn("Tampa", script.soccer_fields_query("State Only Park", "FL"))

    def test_the_top_result_stays_only_when_the_state_matches(self) -> None:
        target = script.ComplexTarget(
            venue_key=make_venue_key("State Only Park", "", "FL"),
            name="State Only Park",
            city="",
            state="FL",
            game_count=1,
        )
        kept = script.record(
            target,
            _hit("State Only Park", "Florida", address="State Only Park, Florida", city="Tampa"),
            query="State Only Park soccer fields FL",
        )
        self.assertEqual(kept["latitude"], 27.9506)
        self.assertFalse(kept["skipped"])
        self.assertEqual(kept["stored_city"], "")
        self.assertEqual(kept["stored_state"], "FL")
        dropped = script.record(
            target,
            _hit("State Only Park", "GA", address="State Only Park, Atlanta, GA", city="Atlanta"),
            query="State Only Park soccer fields FL",
        )
        self.assertIsNone(dropped["latitude"])
        self.assertEqual(dropped["skip_reason"], "different state")
        missing = script.record(
            target,
            _hit("State Only Park", "", address="State Only Park", city=""),
            query="State Only Park soccer fields FL",
        )
        self.assertIsNone(missing["latitude"])
        self.assertEqual(missing["skip_reason"], "no state")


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
                name="Probe State Home",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe State",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            mls_away = ScheduleTeam(
                name="Probe State Away",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe State",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            ecnl_home = ScheduleTeam(
                name="Probe State ECNL Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe State",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            ecnl_away = ScheduleTeam(
                name="Probe State ECNL Away",
                age_group="U14",
                tier="ECNL",
                conference="Probe State",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add_all([mls_home, mls_away, ecnl_home, ecnl_away])
            session.flush()
            session.add_all(
                [
                    self._game(mls_home, mls_away, "State Only Park", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "State Only Park - Field 2", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "Gulf Park", "mls-assist", "", "TX", kick),
                    self._game(mls_home, mls_away, "Half Blank", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "Half Blank", "mls-assist", "", "", kick),
                    self._game(mls_home, mls_away, "Mixed Park", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "Mixed Park", "mls-assist", "", "GA", kick),
                    self._game(mls_home, mls_away, "Open Meadow", "mls-assist", "", "", kick),
                    self._game(mls_home, mls_away, "City Park", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Pinned State", "mls-assist", "", "FL", kick),
                    self._game(mls_home, mls_away, "TBD", "mls-assist", "", "FL", kick),
                    self._game(ecnl_home, ecnl_away, "ECNL Park", "athleteone", "", "FL", kick),
                ]
            )
            session.add_all(
                [
                    self._pin("Mixed Park", "", "GA", None, None, "miss", "miss", kick),
                    self._pin("Pinned State", "", "FL", 30.1, -81.5, "manual", "found", kick),
                ]
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / "mls-unpinned-state-soccer-fields-test.json"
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
        if text == "State Only Park soccer fields FL":
            return _hit("State Only Park", "Florida", address="State Only Park, Tampa, Florida", city="Tampa")
        if text == "Gulf Park soccer fields TX":
            return _hit("Gulf Park", "GA", address="Gulf Park, Atlanta, GA", city="Atlanta")
        if text == "Half Blank soccer fields FL":
            return _hit("Half Blank", "", address="Half Blank", city="")
        if text == "Mixed Park soccer fields FL":
            return _hit("Mixed Park", "FL", address="Mixed Park, Tampa, FL", city="Tampa")
        raise AssertionError(text)

    def test_only_unpinned_blank_city_fields_with_a_state_are_selected(self) -> None:
        with Session(self.engine) as session:
            rows = script.load_targets(session)
        self.assertEqual(
            {(row.name, row.city, row.state, row.game_count) for row in rows},
            {
                ("State Only Park", "", "FL", 2),
                ("Gulf Park", "", "TX", 1),
                ("Half Blank", "", "FL", 1),
                ("Mixed Park", "", "FL", 1),
            },
        )
        keys = {row.venue_key for row in rows}
        self.assertIn(make_venue_key("State Only Park", "", "FL"), keys)
        self.assertNotIn(make_venue_key("Mixed Park", "", "GA"), keys)
        self.assertNotIn(make_venue_key("Pinned State", "", "FL"), keys)
        self.assertNotIn(make_venue_key("Open Meadow", "", ""), keys)
        self.assertNotIn(make_venue_key("City Park", "Tampa", "FL"), keys)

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
                "Gulf Park soccer fields TX",
                "Half Blank soccer fields FL",
                "Mixed Park soccer fields FL",
                "State Only Park soccer fields FL",
            ],
        )
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        text = self.snapshot.read_text(encoding="utf-8")
        self.assertNotIn(FAKE_KEY, text)
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["writes_pins"])
        by_name = {(row["name"], row["stored_state"]): row for row in payload["complexes"]}
        self.assertEqual(
            set(by_name),
            {("Gulf Park", "TX"), ("Half Blank", "FL"), ("Mixed Park", "FL"), ("State Only Park", "FL")},
        )
        kept = by_name[("State Only Park", "FL")]
        self.assertEqual(kept["query"], "State Only Park soccer fields FL")
        self.assertEqual(kept["stored_city"], "")
        self.assertEqual(kept["latitude"], 27.9506)
        self.assertFalse(kept["skipped"])
        self.assertEqual(kept["hit_state"], "Florida")
        self.assertEqual(by_name[("Gulf Park", "TX")]["skip_reason"], "different state")
        self.assertIsNone(by_name[("Gulf Park", "TX")]["latitude"])
        self.assertEqual(by_name[("Half Blank", "FL")]["skip_reason"], "no state")
        self.assertIsNone(by_name[("Half Blank", "FL")]["latitude"])
        self.assertEqual(by_name[("Mixed Park", "FL")]["latitude"], 27.9506)
        names = {row["name"] for row in payload["complexes"]}
        self.assertNotIn("Open Meadow", names)
        self.assertNotIn("City Park", names)
        self.assertNotIn("Pinned State", names)
        self.assertNotIn("ECNL Park", names)
        self.assertNotIn("TBD", names)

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
        state_game = next(row for row in games if row[1] == "State Only Park")
        self.assertEqual(state_game[2], "Keep Me")
        self.assertEqual(state_game[3], "")
        self.assertEqual(state_game[4], "FL")
        self.assertEqual(state_game[5], 2)
        self.assertEqual(state_game[6], 1)
        blank_game = next(row for row in games if row[1] == "Half Blank" and row[4] == "")
        self.assertEqual(blank_game[3], "")
        with Session(self.engine) as session:
            kept = session.get(VenueFieldPoint, make_venue_key("State Only Park", "", "FL"))
            mixed = session.get(VenueFieldPoint, make_venue_key("Mixed Park", "", "FL"))
            gulf = session.get(VenueFieldPoint, make_venue_key("Gulf Park", "", "TX"))
            half = session.get(VenueFieldPoint, make_venue_key("Half Blank", "", "FL"))
            half_blank = session.get(VenueFieldPoint, make_venue_key("Half Blank", "", ""))
            miss = session.get(VenueFieldPoint, make_venue_key("Mixed Park", "", "GA"))
            pinned = session.get(VenueFieldPoint, make_venue_key("Pinned State", "", "FL"))
            assert kept is not None and mixed is not None and miss is not None and pinned is not None
            self.assertIsNone(gulf)
            self.assertIsNone(half)
            self.assertIsNone(half_blank)
            self.assertEqual(kept.pin_rule, "manual")
            self.assertEqual(kept.status, "found")
            self.assertEqual(kept.city, "")
            self.assertEqual(kept.state, "FL")
            self.assertEqual(kept.latitude, 27.9506)
            self.assertEqual(kept.longitude, -82.4572)
            self.assertIsNone(kept.provider)
            self.assertEqual(mixed.pin_rule, "manual")
            self.assertEqual(mixed.city, "")
            self.assertEqual(mixed.state, "FL")
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)
            self.assertEqual(miss.pin_rule, "miss")
            self.assertEqual(pinned.latitude, 30.1)
            self.assertEqual(pinned.longitude, -81.5)
            self.assertEqual(pinned.pin_rule, "manual")
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "ECNL Park")).one()
            self.assertEqual(ecnl.city, "")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.home_score, 2)

    def test_apply_does_not_replace_a_pin_added_after_the_dry_run(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("State Only Park", "", "FL"),
                            "name": "State Only Park",
                            "stored_city": "",
                            "stored_state": "FL",
                            "top_hit_name": "State Only Park",
                            "formatted_address": "State Only Park, Tampa, FL",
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
            session.add(self._pin("State Only Park", "", "FL", 28.1, -81.1, "admin", "found", kick))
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
            pin = session.get(VenueFieldPoint, make_venue_key("State Only Park", "", "FL"))
            assert pin is not None
            self.assertEqual(pin.latitude, 28.1)
            self.assertEqual(pin.longitude, -81.1)
            self.assertEqual(pin.pin_rule, "admin")

    def test_apply_does_not_clear_a_miss_row(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("Mixed Park", "", "GA"),
                            "name": "Mixed Park",
                            "stored_city": "",
                            "stored_state": "GA",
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
            miss = session.get(VenueFieldPoint, make_venue_key("Mixed Park", "", "GA"))
            assert miss is not None
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)
            self.assertEqual(miss.pin_rule, "miss")

    def test_apply_drops_a_state_mismatch_and_a_missing_state(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("Gulf Park", "", "TX"),
                            "name": "Gulf Park",
                            "stored_city": "",
                            "stored_state": "TX",
                            "hit_state": "GA",
                            "latitude": 33.7,
                            "longitude": -84.4,
                            "skipped": False,
                        },
                        {
                            "venue_key": make_venue_key("Half Blank", "", "FL"),
                            "name": "Half Blank",
                            "stored_city": "",
                            "stored_state": "FL",
                            "hit_state": "",
                            "latitude": 27.9,
                            "longitude": -82.4,
                            "skipped": False,
                        },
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
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Gulf Park", "", "TX")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Half Blank", "", "FL")))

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
        self.assertEqual(script.SNAPSHOT.name, "mls-unpinned-state-soccer-fields.json")
        self.assertTrue(seen["closed"])

    def test_apply_rolls_back_when_a_game_row_changes(self) -> None:
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": make_venue_key("State Only Park", "", "FL"),
                            "name": "State Only Park",
                            "stored_city": "",
                            "stored_state": "FL",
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
        with patch.object(script, "_game_rows", side_effect=changed), patch("sys.stdout"):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("Nothing was saved", str(caught.exception))
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("State Only Park", "", "FL")))
            game = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "State Only Park")).one()
            self.assertEqual(game.city, "")
            self.assertEqual(game.state, "FL")


if __name__ == "__main__":
    unittest.main()
