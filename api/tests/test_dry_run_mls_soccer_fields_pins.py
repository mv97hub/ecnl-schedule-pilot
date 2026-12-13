"""MLS pins redone from the complex name plus soccer fields. No production calls."""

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

from app.google_places import FIELD_MASK, SEARCH_URL, PlacesUnavailable, clear_city_cache, lookup_places_text
from app.locations import make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import SoccerComplexHit

API = Path(__file__).resolve().parents[1]
SCRIPT = API / "scripts" / "dry_run_mls_soccer_fields_pins.py"
PLACES_SOURCE = API / "app" / "google_places.py"
FAKE_KEY = "unit-test-google-maps-key-not-a-secret"
OPEN = "Probe Open Park"
PLAIN = "Probe Plain Park"
BLANK = "Blank Park"
SHARED = "Shared Only"
ECNL = "ECNL Only Park"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


script = _load(SCRIPT, "dry_run_mls_soccer_fields_pins")


def _hit(name: str, state: str, *, address: str, city: str, latitude: float, longitude: float) -> SoccerComplexHit:
    return SoccerComplexHit(
        name=name,
        formatted_address=address,
        latitude=latitude,
        longitude=longitude,
        place_id=None,
        kind="venue",
        state=state,
        city=city,
    )


def _forbid_commit() -> None:
    raise AssertionError("commit")


class _Response:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self.status_code = status
        self._payload = payload

    def json(self) -> dict:
        if self.status_code >= 400:
            raise AssertionError("error body")
        return self._payload


def _place_payload(name: str) -> dict:
    return {
        "places": [
            {
                "displayName": {"text": name, "languageCode": "en"},
                "formattedAddress": f"{name}, Atlanta, GA 30301, USA",
                "types": ["sports_complex", "point_of_interest", "establishment"],
                "location": {"latitude": 33.7488, "longitude": -84.3877},
                "addressComponents": [
                    {"longText": "Atlanta", "shortText": "Atlanta", "types": ["locality", "political"]},
                    {
                        "longText": "Georgia",
                        "shortText": "GA",
                        "types": ["administrative_area_level_1", "political"],
                    },
                ],
            }
        ]
    }


class SourceGuardTests(unittest.TestCase):
    def test_the_key_is_read_only_from_the_server_variable(self) -> None:
        places = PLACES_SOURCE.read_text(encoding="utf-8")
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('os.environ.get("GOOGLE_MAPS_API_KEY"', places)
        self.assertNotIn('os.environ.get("NEXT_PUBLIC_', source)
        self.assertNotIn('os.environ.get("EXPO_PUBLIC_', source)
        self.assertNotIn('os.environ["NEXT_PUBLIC_', source)
        self.assertNotIn('os.environ["EXPO_PUBLIC_', source)
        self.assertNotIn("list_teams", source)
        self.assertNotIn("routers.teams", source)
        self.assertNotIn("ScheduleGame.city =", source)
        self.assertNotIn("ScheduleGame.state =", source)
        self.assertNotIn("ScheduleGame.venue_name =", source)
        self.assertNotIn("ScheduleGame.field_name =", source)
        self.assertNotIn("game.city =", source)
        self.assertNotIn("game.state =", source)
        self.assertNotIn("lookup_mls_complex", source)
        self.assertNotIn("lookup_soccer_complex", source)
        self.assertIn("soccer fields", source)
        self.assertIn("CHECKPOINT_EVERY = 100", source)
        self.assertEqual(script.CHECKPOINT_EVERY, 100)


class QueryTests(unittest.TestCase):
    def test_the_query_is_the_name_plus_soccer_fields(self) -> None:
        self.assertEqual(script.soccer_fields_query("Probe Open Park"), "Probe Open Park soccer fields")
        self.assertEqual(script.soccer_fields_query("  Probe Open Park  "), "Probe Open Park soccer fields")
        self.assertNotIn("Tampa", script.soccer_fields_query("Probe Open Park"))
        self.assertNotIn("FL", script.soccer_fields_query("Probe Open Park"))
        self.assertEqual(script.soccer_fields_query("   "), "")

    def setUp(self) -> None:
        clear_city_cache()
        self._previous = os.environ.get("GOOGLE_MAPS_API_KEY")
        os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY

    def tearDown(self) -> None:
        clear_city_cache()
        if self._previous is None:
            os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        else:
            os.environ["GOOGLE_MAPS_API_KEY"] = self._previous

    def test_places_is_asked_for_that_text_with_no_city_bias(self) -> None:
        calls: list[dict] = []

        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert headers is not None and json is not None
            self.assertEqual(url, SEARCH_URL)
            self.assertNotIn("?", url)
            self.assertEqual(headers["X-Goog-Api-Key"], FAKE_KEY)
            self.assertEqual(headers["X-Goog-FieldMask"], FIELD_MASK)
            self.assertNotIn(FAKE_KEY, __import__("json").dumps(json))
            calls.append(json)
            return _Response(_place_payload("Probe Open Park"))

        with patch("app.google_places.httpx.post", side_effect=fake):
            hit = lookup_places_text(script.soccer_fields_query("Probe Open Park"))
        self.assertEqual(calls[0]["textQuery"], "Probe Open Park soccer fields")
        self.assertNotIn("locationBias", calls[0])
        self.assertNotIn("Tampa", calls[0]["textQuery"])
        assert hit is not None
        self.assertEqual(hit.name, "Probe Open Park")


class SoccerFieldsDryRunTests(unittest.TestCase):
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
                name="Probe Soccer Home",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Soccer",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            mls_away = ScheduleTeam(
                name="Probe Soccer Away",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Soccer",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            ecnl_home = ScheduleTeam(
                name="Probe Soccer ECNL Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe Soccer",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            ecnl_away = ScheduleTeam(
                name="Probe Soccer ECNL Away",
                age_group="U14",
                tier="ECNL",
                conference="Probe Soccer",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add_all([mls_home, mls_away, ecnl_home, ecnl_away])
            session.flush()
            session.add_all(
                [
                    self._game(mls_home, mls_away, "Probe Open Park - Field 1", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Probe Open Park - Field 2", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Probe Open Park - Field 1", "mls-assist", "Orlando", "FL", kick),
                    self._game(mls_home, mls_away, PLAIN, "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Probe Plain Park - Field 2", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, BLANK, "mls-assist", "", "", kick),
                    self._game(mls_home, mls_away, "TBD", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, SHARED, "mls-assist", "Tampa", "FL", kick),
                    self._game(ecnl_home, ecnl_away, OPEN, "athleteone", "Tampa", "FL", kick),
                    self._game(ecnl_home, ecnl_away, SHARED, "athleteone", "Tampa", "FL", kick),
                    self._game(ecnl_home, ecnl_away, ECNL, "athleteone", "Tampa", "FL", kick),
                ]
            )
            session.add_all(
                [
                    self._pin(PLAIN, "Tampa", "FL", 4.0, -80.0, "maps", "maps-result", "old address", kick),
                    self._pin(BLANK, "", "", 3.0, -70.0, "admin", "manual", "blank address", kick),
                    self._pin(SHARED, "Tampa", "FL", 6.0, -60.0, "admin", "manual", "shared address", kick),
                    self._pin(ECNL, "Tampa", "FL", 2.0, -50.0, "geoapify", "match", "ecnl address", kick),
                    self._pin(OPEN, "Tampa", "FL", 5.0, -40.0, "admin", "manual", "shared open address", kick),
                    self._pin("Orphan Park", "Miami", "FL", 9.0, -30.0, "admin", "manual", "orphan address", kick),
                ]
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / "mls-soccer-fields-pins-test.json"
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
        latitude: float,
        longitude: float,
        provider: str,
        rule: str,
        address: str,
        kickoff: datetime,
    ) -> VenueFieldPoint:
        return VenueFieldPoint(
            venue_key=make_venue_key(name, city, state),
            venue_name=name,
            city=city,
            state=state,
            status="found",
            provider=provider,
            formatted_address=address,
            latitude=latitude,
            longitude=longitude,
            geocode_kind=rule,
            pin_rule=rule,
            fetched_at=kickoff,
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
                    VenueFieldPoint.venue_name,
                    VenueFieldPoint.city,
                    VenueFieldPoint.state,
                    VenueFieldPoint.latitude,
                    VenueFieldPoint.longitude,
                    VenueFieldPoint.pin_rule,
                    VenueFieldPoint.formatted_address,
                ).order_by(VenueFieldPoint.venue_key)
            ).all()
        )

    def _stored(self) -> tuple[list[tuple], list[tuple]]:
        with Session(self.engine) as session:
            return self._games(session), self._pins(session)

    def _fake_lookup(self, calls: list[tuple[str, str, str]]):
        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit | None:
            calls.append((text, city, state))
            if text == f"{OPEN} soccer fields":
                return _hit(
                    "Probe Open Park Drive",
                    "GA",
                    address="Probe Open Park Drive, Atlanta, GA 30301, United States",
                    city="Atlanta",
                    latitude=27.1,
                    longitude=-82.1,
                )
            if text == f"{PLAIN} soccer fields":
                return _hit(
                    PLAIN,
                    "GA",
                    address="Probe Plain Park, Atlanta, GA 30301, United States",
                    city="Atlanta",
                    latitude=28.2,
                    longitude=-82.2,
                )
            if text == f"{BLANK} soccer fields":
                return None
            raise AssertionError(text)

        return fake

    def test_dry_run_searches_each_mls_name_once_and_writes_no_pin(self) -> None:
        calls: list[tuple[str, str, str]] = []
        before_games, before_pins = self._stored()
        with (
            patch.object(script, "lookup_places_text", side_effect=self._fake_lookup(calls)),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                session.commit = _forbid_commit
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(
            calls,
            [
                (f"{BLANK} soccer fields", "", ""),
                (f"{OPEN} soccer fields", "", ""),
                (f"{PLAIN} soccer fields", "", ""),
            ],
        )
        printed = "".join(lines)
        self.assertNotIn(FAKE_KEY, printed)
        self.assertNotIn("Tampa", printed)
        self.assertNotIn("Orlando", printed)
        self.assertNotIn("--apply", printed)
        text = self.snapshot.read_text(encoding="utf-8")
        self.assertNotIn(FAKE_KEY, text)
        payload = json.loads(text)
        self.assertTrue(payload["complete"])
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["writes_pins"])
        by_name = {row["name"]: row for row in payload["complexes"]}
        self.assertEqual(set(by_name), {BLANK, OPEN, PLAIN})
        opened = by_name[OPEN]
        self.assertEqual(opened["query"], f"{OPEN} soccer fields")
        self.assertNotIn("Tampa", opened["query"])
        self.assertNotIn("Orlando", opened["query"])
        self.assertEqual(opened["latitude"], 27.1)
        self.assertEqual(opened["hit_state"], "GA")
        self.assertFalse(opened["skipped"])
        self.assertNotIn("skip_reason", opened)
        self.assertEqual(
            [pin["venue_key"] for pin in opened["pins"]],
            [make_venue_key(OPEN, "Orlando", "FL")],
        )
        self.assertEqual(by_name[PLAIN]["game_count"], 2)
        self.assertEqual(by_name[PLAIN]["latitude"], 28.2)
        self.assertEqual(by_name[PLAIN]["top_hit_name"], PLAIN)
        self.assertIsNone(by_name[BLANK]["latitude"])
        self.assertFalse(by_name[BLANK]["skipped"])
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)

    def test_a_stopped_run_resumes_after_the_last_saved_field(self) -> None:
        calls: list[str] = []

        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit:
            calls.append(text)
            if text.startswith(BLANK):
                raise PlacesUnavailable()
            return _hit(PLAIN, "GA", address="Probe Plain Park, Atlanta, GA 30301, United States", city="Atlanta", latitude=28.2, longitude=-82.2)

        with (
            patch.object(script, "lookup_places_text", side_effect=fake),
            patch("places_dry_run_lib.time.sleep", return_value=None),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        self.assertEqual(calls, [f"{BLANK} soccer fields"] * 4)
        partial = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["complexes"][0]["name"], BLANK)
        self.assertEqual(partial["complexes"][0]["skip_reason"], "lookup unavailable")
        calls.clear()
        with (
            patch.object(script, "lookup_places_text", side_effect=fake),
            patch("places_dry_run_lib.time.sleep", return_value=None),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(calls, [f"{OPEN} soccer fields", f"{PLAIN} soccer fields"])
        finished = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(finished["complete"])
        self.assertEqual(finished["complexes"][0]["skip_reason"], "lookup unavailable")
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text(encoding="utf-8"))

    def test_a_crash_resumes_from_the_last_checkpoint(self) -> None:
        targets = [
            script.NameTarget(
                venue_key=f"field {index:03d}",
                name=f"Field {index:03d}",
                city="",
                state="",
                game_count=1,
                pins=(
                    script.FieldPin(
                        venue_key=f"field {index:03d}|tampa|FL",
                        name=f"Field {index:03d}",
                        city="Tampa",
                        state="FL",
                    ),
                ),
            )
            for index in range(101)
        ]
        hit = _hit("Field", "GA", address="Field, Atlanta, GA 30301, United States", city="Atlanta", latitude=1.0, longitude=-2.0)
        calls: list[str] = []

        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit:
            calls.append(text)
            if text == "Field 100 soccer fields":
                raise RuntimeError("stopped")
            return hit

        with (
            patch.object(script, "load_targets", return_value=targets),
            patch.object(script, "lookup_places_text", side_effect=fake),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(RuntimeError):
                    script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        partial = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertFalse(partial["complete"])
        self.assertEqual(len(partial["complexes"]), 100)
        self.assertEqual(partial["complexes"][-1]["name"], "Field 099")
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text(encoding="utf-8"))
        calls.clear()

        def finish(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit:
            calls.append(text)
            return hit

        with (
            patch.object(script, "load_targets", return_value=targets),
            patch.object(script, "lookup_places_text", side_effect=finish),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(calls, ["Field 100 soccer fields"])
        finished = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(finished["complete"])
        self.assertEqual(len(finished["complexes"]), 101)

    def test_a_partial_snapshot_is_not_applied(self) -> None:
        before_games, before_pins = self._stored()
        payload = {
            "complete": False,
            "dry_run": True,
            "writes_pins": False,
            "complexes": [
                {
                    "venue_key": PLAIN.casefold(),
                    "name": PLAIN,
                    "latitude": 28.2,
                    "longitude": -82.2,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with (
            patch.object(script, "lookup_places_text", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)

    def test_apply_replaces_only_mls_pins_with_the_top_result(self) -> None:
        calls: list[tuple[str, str, str]] = []
        before_games, before_pins = self._stored()
        with (
            patch.object(script, "lookup_places_text", side_effect=self._fake_lookup(calls)),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                session.commit = _forbid_commit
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
        self.assertNotEqual(pins, before_pins)
        orlando_game = next(row for row in games if row[1] == "Probe Open Park - Field 1" and row[3] == "Orlando")
        self.assertEqual(orlando_game[2], "Keep Me")
        self.assertEqual(orlando_game[3], "Orlando")
        self.assertEqual(orlando_game[4], "FL")
        blank_game = next(row for row in games if row[1] == BLANK)
        self.assertEqual(blank_game[2], "Keep Me")
        self.assertEqual(blank_game[3], "")
        self.assertEqual(blank_game[4], "")
        ecnl_game = next(row for row in games if row[1] == ECNL)
        self.assertEqual(ecnl_game[7], "athleteone")
        with Session(self.engine) as session:
            opened = session.get(VenueFieldPoint, make_venue_key(OPEN, "Orlando", "FL"))
            shared_open = session.get(VenueFieldPoint, make_venue_key(OPEN, "Tampa", "FL"))
            plain = session.get(VenueFieldPoint, make_venue_key(PLAIN, "Tampa", "FL"))
            blank = session.get(VenueFieldPoint, make_venue_key(BLANK, "", ""))
            shared = session.get(VenueFieldPoint, make_venue_key(SHARED, "Tampa", "FL"))
            ecnl = session.get(VenueFieldPoint, make_venue_key(ECNL, "Tampa", "FL"))
            orphan = session.get(VenueFieldPoint, make_venue_key("Orphan Park", "Miami", "FL"))
            assert opened is not None and plain is not None and shared_open is not None
            assert blank is not None and shared is not None and ecnl is not None and orphan is not None
            self.assertEqual(opened.venue_name, OPEN)
            self.assertEqual(opened.city, "Orlando")
            self.assertEqual(opened.state, "FL")
            self.assertEqual(opened.latitude, 27.1)
            self.assertEqual(opened.longitude, -82.1)
            self.assertEqual(opened.pin_rule, "manual")
            self.assertEqual(opened.geocode_kind, "manual")
            self.assertIsNone(opened.provider)
            self.assertIsNone(opened.formatted_address)
            self.assertEqual(plain.venue_name, PLAIN)
            self.assertEqual(plain.city, "Tampa")
            self.assertEqual(plain.state, "FL")
            self.assertEqual(plain.latitude, 28.2)
            self.assertEqual(plain.longitude, -82.2)
            self.assertEqual(plain.pin_rule, "manual")
            self.assertIsNone(plain.formatted_address)
            self.assertEqual(shared_open.latitude, 5.0)
            self.assertEqual(shared_open.pin_rule, "manual")
            self.assertEqual(shared_open.formatted_address, "shared open address")
            self.assertEqual(blank.latitude, 3.0)
            self.assertEqual(blank.formatted_address, "blank address")
            self.assertEqual(blank.pin_rule, "manual")
            self.assertEqual(shared.latitude, 6.0)
            self.assertEqual(shared.formatted_address, "shared address")
            self.assertEqual(ecnl.latitude, 2.0)
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.formatted_address, "ecnl address")
            self.assertEqual(ecnl.pin_rule, "match")
            self.assertEqual(orphan.latitude, 9.0)
            self.assertEqual(orphan.formatted_address, "orphan address")

    def test_missing_key_does_not_open_the_database(self) -> None:
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        with patch.object(script, "SessionLocal", side_effect=AssertionError("db")):
            with patch("sys.stdout"):
                self.assertEqual(script.main([]), 1)

    def test_apply_does_not_call_places(self) -> None:
        seen: dict[str, object] = {}

        def fake_apply(session: Session, snapshot_path: Path) -> int:
            seen["path"] = snapshot_path
            return 0

        class _Session:
            def close(self) -> None:
                seen["closed"] = True

        fake = _Session()
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        try:
            with (
                patch.object(script, "apply_snapshot", side_effect=fake_apply),
                patch.object(script, "dry_run", side_effect=AssertionError("lookup")),
                patch.object(script, "lookup_places_text", side_effect=AssertionError("places")),
                patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
                patch.object(script, "SessionLocal", return_value=fake),
            ):
                self.assertEqual(script.main(["--apply"]), 0)
        finally:
            os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        self.assertEqual(seen["path"], script.SNAPSHOT)
        self.assertEqual(script.SNAPSHOT.name, "mls-places-soccer-fields-pins.json")
        self.assertTrue(seen["closed"])


if __name__ == "__main__":
    unittest.main()
