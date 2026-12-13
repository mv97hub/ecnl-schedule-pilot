"""Dry runs for hyphenated MLS names and name-only Places searches. No production calls."""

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
HYPHEN_SCRIPT = API / "scripts" / "dry_run_mls_places_hyphen_pins.py"
NAME_SCRIPT = API / "scripts" / "dry_run_mls_places_name_only_pins.py"
LIB_SCRIPT = API / "scripts" / "places_dry_run_lib.py"
PLACES_SOURCE = API / "app" / "google_places.py"
FAKE_KEY = "unit-test-google-maps-key-not-a-secret"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


hyphen = _load(HYPHEN_SCRIPT, "dry_run_mls_places_hyphen_pins")
name_only = _load(NAME_SCRIPT, "dry_run_mls_places_name_only_pins")


def _hit(
    name: str,
    state: str,
    *,
    address: str,
    city: str,
    kind: str = "venue",
) -> SoccerComplexHit:
    return SoccerComplexHit(
        name=name,
        formatted_address=address,
        latitude=27.9506,
        longitude=-82.4572,
        place_id=None,
        kind=kind,
        state=state,
        city=city,
    )


class _Response:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self.status_code = status
        self._payload = payload

    def json(self) -> dict:
        if self.status_code >= 400:
            raise AssertionError("error body")
        return self._payload


def _city_payload() -> dict:
    return {
        "places": [
            {
                "displayName": {"text": "Tampa", "languageCode": "en"},
                "types": ["locality", "political"],
                "location": {"latitude": 27.95, "longitude": -82.46},
                "addressComponents": [
                    {"longText": "Tampa", "shortText": "Tampa", "types": ["locality", "political"]},
                    {"longText": "Florida", "shortText": "FL", "types": ["administrative_area_level_1", "political"]},
                ],
            }
        ]
    }


def _place_payload(name: str, city: str, state_short: str, state_long: str, *, types: list[str] | None = None) -> dict:
    return {
        "places": [
            {
                "displayName": {"text": name, "languageCode": "en"},
                "formattedAddress": f"{name}, {city}, {state_short} 33601, USA",
                "types": types or ["sports_complex", "point_of_interest", "establishment"],
                "location": {"latitude": 27.9506, "longitude": -82.4572},
                "addressComponents": [
                    {"longText": city, "shortText": city, "types": ["locality", "political"]},
                    {
                        "longText": state_long,
                        "shortText": state_short,
                        "types": ["administrative_area_level_1", "political"],
                    },
                ],
            }
        ]
    }


class SourceGuardTests(unittest.TestCase):
    def test_the_key_is_read_only_from_the_server_variable(self) -> None:
        places = PLACES_SOURCE.read_text(encoding="utf-8")
        self.assertIn('os.environ.get("GOOGLE_MAPS_API_KEY"', places)
        for path in (HYPHEN_SCRIPT, NAME_SCRIPT, LIB_SCRIPT, PLACES_SOURCE):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn('os.environ.get("NEXT_PUBLIC_', source)
            self.assertNotIn('os.environ.get("EXPO_PUBLIC_', source)
            self.assertNotIn('os.environ["NEXT_PUBLIC_', source)
            self.assertNotIn('os.environ["EXPO_PUBLIC_', source)
            self.assertNotIn("list_teams", source)
            self.assertNotIn("routers.teams", source)
        for path in (HYPHEN_SCRIPT, LIB_SCRIPT, PLACES_SOURCE):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("--apply", source)
            self.assertNotIn("session.commit", source)
            self.assertNotIn("ScheduleGame.city", source)
        name_source = NAME_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("--apply", name_source)
        self.assertNotIn("ScheduleGame.city =", name_source)
        self.assertNotIn("ScheduleGame.state =", name_source)
        self.assertNotIn("game.city =", name_source)
        self.assertNotIn("game.state =", name_source)


class HyphenNameTests(unittest.TestCase):
    def test_the_text_left_of_the_first_hyphen_is_the_field(self) -> None:
        self.assertEqual(hyphen.name_left_of_hyphen("Jennings Park - Field 1/Turf"), "Jennings Park")
        self.assertEqual(hyphen.name_left_of_hyphen("Miami Dade College - Kendall Campus - Field 4"), "Miami Dade College")
        self.assertEqual(hyphen.name_left_of_hyphen("Atlanta United Training Ground - 5"), "Atlanta United Training Ground")
        self.assertIsNone(hyphen.name_left_of_hyphen("Probe Open Park"))
        self.assertIsNone(hyphen.name_left_of_hyphen(" - Field 1"))
        self.assertEqual(hyphen.city_state_query("Jennings Park", "Tampa", "FL"), "Jennings Park, Tampa, FL")
        self.assertNotIn("soccer", hyphen.city_state_query("Jennings Park", "Tampa", "FL"))


class PlacesTextTests(unittest.TestCase):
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

    def test_name_only_text_is_not_given_a_city_or_a_bias(self) -> None:
        calls: list[dict] = []

        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert headers is not None and json is not None
            self.assertEqual(url, SEARCH_URL)
            self.assertNotIn("?", url)
            self.assertEqual(headers["X-Goog-Api-Key"], FAKE_KEY)
            self.assertEqual(headers["X-Goog-FieldMask"], FIELD_MASK)
            self.assertEqual(timeout, 12.0)
            self.assertNotIn(FAKE_KEY, __import__("json").dumps(json))
            calls.append(json)
            return _Response(_place_payload("Jennings Park - Field 1/Turf", "Tampa", "FL", "Florida"))

        with patch("app.google_places.httpx.post", side_effect=fake):
            hit = lookup_places_text("Jennings Park - Field 1/Turf")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["textQuery"], "Jennings Park - Field 1/Turf")
        self.assertNotIn("locationBias", calls[0])
        self.assertNotIn("soccer", calls[0]["textQuery"])
        assert hit is not None
        self.assertEqual(hit.city, "Tampa")
        self.assertEqual(hit.name, "Jennings Park - Field 1/Turf")

    def test_a_city_bias_does_not_change_the_text(self) -> None:
        calls: list[dict] = []

        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert json is not None
            calls.append(json)
            if json["textQuery"] == "Tampa, FL":
                return _Response(_city_payload())
            return _Response(_place_payload("Jennings Park", "Tampa", "FL", "Florida"))

        with patch("app.google_places.httpx.post", side_effect=fake):
            hit = lookup_places_text("Jennings Park", city="Tampa", state="FL")
        self.assertEqual(calls[0]["textQuery"], "Tampa, FL")
        self.assertEqual(calls[1]["textQuery"], "Jennings Park")
        self.assertNotIn("soccer", calls[1]["textQuery"])
        self.assertEqual(calls[1]["locationBias"]["circle"]["center"], {"latitude": 27.95, "longitude": -82.46})
        assert hit is not None
        self.assertEqual(hit.state, "FL")

    def test_a_failed_call_does_not_raise_the_key(self) -> None:
        def denied(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            return _Response({}, status=403)

        with patch("app.google_places.httpx.post", side_effect=denied):
            with self.assertRaises(PlacesUnavailable) as caught:
                lookup_places_text("Probe Open Park")
        self.assertEqual(caught.exception.args, ())
        self.assertNotIn(FAKE_KEY, repr(caught.exception))

    def test_blank_text_does_not_call_places(self) -> None:
        with patch("app.google_places.httpx.post", side_effect=AssertionError("places")):
            self.assertIsNone(lookup_places_text("  "))


class _DryRunBase(unittest.TestCase):
    script = hyphen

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
                name="Probe Follow Home",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Follow",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            mls_away = ScheduleTeam(
                name="Probe Follow Away",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Follow",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            ecnl_home = ScheduleTeam(
                name="Probe Follow ECNL Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe Follow",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            ecnl_away = ScheduleTeam(
                name="Probe Follow ECNL Away",
                age_group="U14",
                tier="ECNL",
                conference="Probe Follow",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add_all([mls_home, mls_away, ecnl_home, ecnl_away])
            session.flush()
            session.add_all(
                [
                    self._game(mls_home, mls_away, "Jennings Park - Field 1/Turf", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Atlanta United Training Ground - 5", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Miami Dade College - Kendall Campus", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Probe Open Park - Field 2", "mls-assist", "Orlando", "FL", kick),
                    self._game(mls_home, mls_away, "Probe Plain Park", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Somers Point", "mls-assist", "Somers Point", "NJ", kick),
                    self._game(mls_home, mls_away, "TBD", "mls-assist", "Tampa", "FL", kick),
                    self._game(mls_home, mls_away, "Blank Park - Field 1/Turf", "mls-assist", "", "", kick),
                    self._game(ecnl_home, ecnl_away, "ECNL Only - Field 1/Turf", "athleteone", "Tampa", "FL", kick),
                ]
            )
            session.add(
                VenueFieldPoint(
                    venue_key=make_venue_key("Probe Plain Park", "Tampa", "FL"),
                    venue_name="Probe Plain Park",
                    city="Tampa",
                    state="FL",
                    status="found",
                    latitude=30.1,
                    longitude=-81.5,
                    geocode_kind="manual",
                    pin_rule="manual",
                    fetched_at=kick,
                )
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / f"{self.script.__name__}-followup.json"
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
                ).order_by(VenueFieldPoint.venue_key)
            ).all()
        )

    def _stored(self) -> tuple[list[tuple], list[tuple]]:
        with Session(self.engine) as session:
            return self._games(session), self._pins(session)


class HyphenDryRunTests(_DryRunBase):
    script = hyphen

    def _target(self, name: str, city: str = "Tampa", state: str = "FL") -> hyphen.ComplexTarget:
        return hyphen.ComplexTarget(venue_key=make_venue_key(name, city, state), name=name, city=city, state=state, game_count=1)

    def test_a_shortened_field_is_kept_and_a_road_or_other_place_is_not(self) -> None:
        kept = self._target("Jennings Park - Field 1/Turf")
        hit = _hit(
            "Jennings Park",
            "FL",
            address="Jennings Park, Tampa, FL 33601, United States",
            city="Tampa",
        )
        row = hyphen.record(kept, hit, search_name="Jennings Park", query="Jennings Park, Tampa, FL")
        self.assertEqual(row["latitude"], 27.9506)
        self.assertFalse(row["skipped"])
        road = hyphen.record(
            kept,
            _hit("Jennings Park Drive", "FL", address="Jennings Park Drive, Tampa, FL 33601, United States", city="Tampa"),
            search_name="Jennings Park",
            query="Jennings Park, Tampa, FL",
        )
        self.assertIsNone(road["latitude"])
        self.assertEqual(road["skip_reason"], "street or trail")
        center = hyphen.record(
            self._target("Somers Point", "Somers Point", "NJ"),
            _hit("Somers Point", "NJ", address="Somers Point, NJ 08244, United States", city="Somers Point", kind="city"),
            search_name="Somers Point",
            query="Somers Point, Somers Point, NJ",
        )
        self.assertEqual(center["skip_reason"], "town or city center")
        other = hyphen.record(
            kept,
            _hit("Field 1 Turf", "FL", address="Field 1 Turf, Tampa, FL 33601, United States", city="Tampa"),
            search_name="Jennings Park",
            query="Jennings Park, Tampa, FL",
        )
        self.assertEqual(other["skip_reason"], "different place")
        wrong_state = hyphen.record(
            kept,
            _hit("Jennings Park", "GA", address="Jennings Park, Tampa, GA 33601, United States", city="Tampa"),
            search_name="Jennings Park",
            query="Jennings Park, Tampa, FL",
        )
        self.assertEqual(wrong_state["skip_reason"], "different state")
        self.assertIsNone(wrong_state["latitude"])
        other_city = hyphen.record(
            kept,
            _hit("Jennings Park", "FL", address="Jennings Park, Pregnall, FL 29445, United States", city="Pregnall"),
            search_name="Jennings Park",
            query="Jennings Park, Tampa, FL",
        )
        self.assertEqual(other_city["skip_reason"], "different city")

    def test_dry_run_searches_the_short_name_and_writes_no_pin(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit | None:
            calls.append((text, city, state))
            if text == "Jennings Park, Tampa, FL":
                return _hit("Jennings Park", "FL", address="Jennings Park, Tampa, FL 33601, United States", city="Tampa")
            if text == "Atlanta United Training Ground, Tampa, FL":
                return _hit(
                    "Atlanta United Training Ground Drive",
                    "FL",
                    address="Atlanta United Training Ground Drive, Tampa, FL 33601, United States",
                    city="Tampa",
                )
            if text == "Miami Dade College, Tampa, FL":
                return _hit(
                    "Miami Dade College",
                    "FL",
                    address="Miami Dade College, Tampa, FL 33101, United States",
                    city="Tampa",
                )
            raise AssertionError(text)

        before_games, before_pins = self._stored()
        with (
            patch.object(hyphen, "lookup_places_text", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                session.commit = _forbid_commit
                code = hyphen.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(
            calls,
            [
                ("Atlanta United Training Ground, Tampa, FL", "Tampa", "FL"),
                ("Jennings Park, Tampa, FL", "Tampa", "FL"),
                ("Miami Dade College, Tampa, FL", "Tampa", "FL"),
            ],
        )
        printed = "".join(lines)
        self.assertNotIn(FAKE_KEY, printed)
        self.assertNotIn("--apply", printed)
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(payload["complete"])
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["writes_pins"])
        by_name = {row["name"]: row for row in payload["complexes"]}
        self.assertEqual(by_name["Jennings Park - Field 1/Turf"]["search_name"], "Jennings Park")
        self.assertEqual(by_name["Jennings Park - Field 1/Turf"]["query"], "Jennings Park, Tampa, FL")
        self.assertEqual(by_name["Jennings Park - Field 1/Turf"]["latitude"], 27.9506)
        self.assertFalse(by_name["Jennings Park - Field 1/Turf"]["skipped"])
        self.assertEqual(by_name["Miami Dade College - Kendall Campus"]["search_name"], "Miami Dade College")
        self.assertEqual(by_name["Atlanta United Training Ground - 5"]["skip_reason"], "street or trail")
        self.assertIsNone(by_name["Atlanta United Training Ground - 5"]["latitude"])
        self.assertEqual(by_name["Probe Open Park"]["skip_reason"], "no hyphen")
        self.assertEqual(by_name["Probe Open Park"]["query"], "")
        self.assertEqual(by_name["Probe Plain Park"]["skip_reason"], "no hyphen")
        self.assertNotIn("ECNL Only - Field 1/Turf", by_name)
        self.assertNotIn("TBD", by_name)
        self.assertNotIn("Blank Park - Field 1/Turf", by_name)
        self.assertEqual(payload["counts"]["hits"], 2)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        blank_game = next(row for row in games if row[1] == "Blank Park - Field 1/Turf")
        self.assertEqual(blank_game[3], "")
        self.assertEqual(blank_game[4], "")

    def test_a_later_run_continues_after_an_unavailable_complex(self) -> None:
        calls: list[str] = []

        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit:
            calls.append(text)
            if text.startswith("Atlanta"):
                raise PlacesUnavailable()
            return _hit("Jennings Park", "FL", address="Jennings Park, Tampa, FL 33601, United States", city="Tampa")

        with (
            patch.object(hyphen, "lookup_places_text", side_effect=fake),
            patch("places_dry_run_lib.time.sleep", return_value=None),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(hyphen.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        self.assertEqual(calls, ["Atlanta United Training Ground, Tampa, FL"] * 4)
        partial = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["complexes"][0]["skip_reason"], "lookup unavailable")
        calls.clear()
        with (
            patch.object(hyphen, "lookup_places_text", side_effect=fake),
            patch("places_dry_run_lib.time.sleep", return_value=None),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(hyphen.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(
            calls,
            ["Jennings Park, Tampa, FL", "Miami Dade College, Tampa, FL"],
        )
        finished = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(finished["complete"])
        self.assertEqual(finished["complexes"][0]["skip_reason"], "lookup unavailable")

    def test_missing_key_and_apply_do_not_open_the_database(self) -> None:
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        with patch.object(hyphen, "SessionLocal", side_effect=AssertionError("db")):
            with patch("sys.stdout"):
                self.assertEqual(hyphen.main([]), 1)
        os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        with patch.object(hyphen, "SessionLocal", side_effect=AssertionError("db")), patch("sys.stderr"):
            with self.assertRaises(SystemExit):
                hyphen.main(["--apply"])


class NameOnlyDryRunTests(_DryRunBase):
    script = name_only

    def _target(self, name: str, city: str, state: str) -> name_only.ComplexTarget:
        return name_only.ComplexTarget(
            venue_key=make_venue_key(name, city, state),
            name=name,
            city=city,
            state=state,
            game_count=1,
        )

    def test_the_place_name_has_to_be_the_complex_and_the_stored_city_is_ignored(self) -> None:
        target = self._target("Probe Open Park", "Orlando", "FL")
        kept = name_only.record(
            target,
            _hit("Probe Open Park", "FL", address="Probe Open Park, Tampa, FL 33601, United States", city="Tampa"),
            query="Probe Open Park",
        )
        self.assertEqual(kept["latitude"], 27.9506)
        self.assertEqual(kept["hit_city"], "Tampa")
        self.assertEqual(kept["stored_city"], "Orlando")
        self.assertFalse(kept["skipped"])
        street = name_only.record(
            target,
            _hit("Probe Open Park Drive", "FL", address="Probe Open Park Drive, Tampa, FL 33601, United States", city="Tampa"),
            query="Probe Open Park",
        )
        self.assertEqual(street["skip_reason"], "street or trail")
        self.assertEqual(street["hit_city"], "Tampa")
        self.assertIsNone(street["latitude"])
        center = name_only.record(
            self._target("Somers Point", "Somers Point", "NJ"),
            _hit("Somers Point", "NJ", address="Somers Point, NJ 08244, United States", city="Somers Point", kind="venue"),
            query="Somers Point",
        )
        self.assertEqual(center["skip_reason"], "town or city center")
        other = name_only.record(
            target,
            _hit("Somewhere Else", "FL", address="Somewhere Else, Tampa, FL 33601, United States", city="Tampa"),
            query="Probe Open Park",
        )
        self.assertEqual(other["skip_reason"], "different place")
        wrong_state = name_only.record(
            target,
            _hit("Probe Open Park", "GA", address="Probe Open Park, Atlanta, GA 30301, United States", city="Atlanta"),
            query="Probe Open Park",
        )
        self.assertEqual(wrong_state["skip_reason"], "different state")
        self.assertEqual(wrong_state["hit_city"], "Atlanta")
        self.assertIsNone(wrong_state["latitude"])
        blank_state = name_only.record(
            self._target("Blank Park - Field 1/Turf", "", ""),
            _hit(
                "Blank Park - Field 1/Turf",
                "TX",
                address="Blank Park - Field 1/Turf, Austin, TX 78701, United States",
                city="Austin",
            ),
            query="Blank Park - Field 1/Turf",
        )
        self.assertEqual(blank_state["hit_city"], "Austin")
        self.assertEqual(blank_state["latitude"], 27.9506)
        self.assertFalse(blank_state["skipped"])

    def test_dry_run_searches_the_complex_name_and_writes_no_pin(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit | None:
            calls.append((text, city, state))
            if text == "Probe Open Park":
                return _hit("Probe Open Park", "FL", address="Probe Open Park, Tampa, FL 33601, United States", city="Tampa")
            if text == "Probe Plain Park":
                return _hit(
                    "Probe Plain Park Drive",
                    "FL",
                    address="Probe Plain Park Drive, Tampa, FL 33601, United States",
                    city="Tampa",
                )
            if text == "Atlanta United Training Ground - 5":
                return _hit(
                    "Atlanta United Training Ground - 5",
                    "GA",
                    address="Atlanta United Training Ground - 5, Marietta, GA 30060, United States",
                    city="Marietta",
                )
            if text == "Jennings Park - Field 1/Turf":
                return _hit("Jennings Park", "FL", address="Jennings Park, Tampa, FL 33601, United States", city="Tampa")
            if text == "Miami Dade College - Kendall Campus":
                return _hit(
                    "Miami Dade College - Kendall Campus",
                    "FL",
                    address="Miami Dade College - Kendall Campus, Tampa, FL 33101, United States",
                    city="Tampa",
                )
            if text == "Blank Park - Field 1/Turf":
                return _hit(
                    "Blank Park - Field 1/Turf",
                    "TX",
                    address="Blank Park - Field 1/Turf, Austin, TX 78701, United States",
                    city="Austin",
                )
            if text == "Somers Point":
                return _hit(
                    "Somers Point",
                    "NJ",
                    address="Somers Point, NJ 08244, United States",
                    city="Somers Point",
                    kind="city",
                )
            return None

        before_games, before_pins = self._stored()
        with (
            patch.object(name_only, "lookup_places_text", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                session.commit = _forbid_commit
                code = name_only.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        queries = [text for text, city, state in calls]
        self.assertEqual(
            queries,
            [
                "Atlanta United Training Ground - 5",
                "Blank Park - Field 1/Turf",
                "Jennings Park - Field 1/Turf",
                "Miami Dade College - Kendall Campus",
                "Probe Open Park",
                "Probe Plain Park",
                "Somers Point",
            ],
        )
        self.assertTrue(all(city == "" and state == "" for _text, city, state in calls))
        self.assertTrue(all("soccer" not in text and "Orlando" not in text for text in queries))
        printed = "".join(lines)
        self.assertNotIn(FAKE_KEY, printed)
        self.assertNotIn("--apply", printed)
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(payload["dry_run"])
        self.assertFalse(payload["writes_pins"])
        by_name = {row["name"]: row for row in payload["complexes"]}
        opened = by_name["Probe Open Park"]
        self.assertEqual(opened["query"], "Probe Open Park")
        self.assertEqual(opened["stored_city"], "Orlando")
        self.assertEqual(opened["hit_city"], "Tampa")
        self.assertEqual(opened["latitude"], 27.9506)
        self.assertFalse(opened["skipped"])
        self.assertEqual(by_name["Probe Plain Park"]["skip_reason"], "street or trail")
        self.assertEqual(by_name["Probe Plain Park"]["hit_city"], "Tampa")
        self.assertIsNone(by_name["Probe Plain Park"]["latitude"])
        self.assertEqual(by_name["Atlanta United Training Ground - 5"]["skip_reason"], "different state")
        self.assertEqual(by_name["Atlanta United Training Ground - 5"]["hit_city"], "Marietta")
        self.assertEqual(by_name["Jennings Park - Field 1/Turf"]["query"], "Jennings Park - Field 1/Turf")
        self.assertEqual(by_name["Jennings Park - Field 1/Turf"]["top_hit_name"], "Jennings Park")
        self.assertFalse(by_name["Jennings Park - Field 1/Turf"]["skipped"])
        self.assertEqual(by_name["Blank Park - Field 1/Turf"]["hit_city"], "Austin")
        self.assertEqual(by_name["Blank Park - Field 1/Turf"]["stored_city"], "")
        self.assertEqual(by_name["Somers Point"]["skip_reason"], "town or city center")
        self.assertNotIn("ECNL Only - Field 1/Turf", by_name)
        self.assertNotIn("TBD", by_name)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        orlando = next(row for row in games if row[1] == "Probe Open Park - Field 2")
        self.assertEqual(orlando[3], "Orlando")
        self.assertEqual(orlando[4], "FL")
        blank_game = next(row for row in games if row[1] == "Blank Park - Field 1/Turf")
        self.assertEqual(blank_game[3], "")
        self.assertEqual(blank_game[4], "")
        self.assertEqual(blank_game[2], "Keep Me")

    def test_missing_key_does_not_open_the_database(self) -> None:
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        with patch.object(name_only, "SessionLocal", side_effect=AssertionError("db")):
            with patch("sys.stdout"):
                self.assertEqual(name_only.main([]), 1)

    def test_apply_flag_reads_the_snapshot_and_does_not_call_places(self) -> None:
        seen: dict[str, object] = {}

        def fake_apply(session: Session, snapshot_path: Path) -> int:
            seen["session"] = session
            seen["path"] = snapshot_path
            return 0

        class _Session:
            def close(self) -> None:
                seen["closed"] = True

        fake = _Session()
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        try:
            with (
                patch.object(name_only, "apply_snapshot", side_effect=fake_apply),
                patch.object(name_only, "dry_run", side_effect=AssertionError("lookup")),
                patch.object(name_only, "lookup_places_text", side_effect=AssertionError("places")),
                patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
                patch.object(name_only, "SessionLocal", return_value=fake),
            ):
                self.assertEqual(name_only.main(["--apply"]), 0)
        finally:
            os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        self.assertIs(seen["session"], fake)
        self.assertEqual(seen["path"], name_only.SNAPSHOT)
        self.assertEqual(name_only.SNAPSHOT.name, "mls-places-name-only-pins.json")
        self.assertTrue(seen["closed"])
        with (
            patch.object(name_only, "dry_run", return_value=0) as dry,
            patch.object(name_only, "apply_snapshot", side_effect=AssertionError("save")),
            patch.object(name_only, "SessionLocal", return_value=fake),
        ):
            self.assertEqual(name_only.main([]), 0)
        dry.assert_called_once()
        self.assertEqual(dry.call_args.kwargs["snapshot_path"], name_only.SNAPSHOT)

    def test_apply_saves_a_pin_only_when_the_place_name_is_the_complex(self) -> None:
        before_games, before_pins = self._stored()
        self._write_dry_run_snapshot()
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        by_name = {row["name"]: row for row in payload["complexes"]}
        atlanta = by_name["Atlanta United Training Ground - 5"]
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            session.add(
                VenueFieldPoint(
                    venue_key=atlanta["venue_key"],
                    venue_name=atlanta["name"],
                    city="Tampa",
                    state="FL",
                    status="found",
                    latitude=33.9,
                    longitude=-84.4,
                    geocode_kind="manual",
                    pin_rule="manual",
                    fetched_at=kick,
                )
            )
            session.commit()
        with (
            patch.object(name_only, "lookup_places_text", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                self.assertEqual(name_only.apply_snapshot(session, self.snapshot), 0)
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertNotEqual(pins, before_pins)
        orlando = next(row for row in games if row[1] == "Probe Open Park - Field 2")
        self.assertEqual(orlando[3], "Orlando")
        self.assertEqual(orlando[4], "FL")
        blank_game = next(row for row in games if row[1] == "Blank Park - Field 1/Turf")
        self.assertEqual(blank_game[3], "")
        self.assertEqual(blank_game[4], "")
        self.assertEqual(blank_game[2], "Keep Me")
        with Session(self.engine) as session:
            opened = session.get(VenueFieldPoint, by_name["Probe Open Park"]["venue_key"])
            plain = session.get(VenueFieldPoint, by_name["Probe Plain Park"]["venue_key"])
            atlanta_pin = session.get(VenueFieldPoint, atlanta["venue_key"])
            jennings = session.get(VenueFieldPoint, by_name["Jennings Park - Field 1/Turf"]["venue_key"])
            miami = session.get(VenueFieldPoint, by_name["Miami Dade College - Kendall Campus"]["venue_key"])
            blank_pin = session.get(VenueFieldPoint, by_name["Blank Park - Field 1/Turf"]["venue_key"])
            somers = session.get(VenueFieldPoint, by_name["Somers Point"]["venue_key"])
            assert opened is not None and plain is not None and atlanta_pin is not None
            assert jennings is not None and miami is not None and blank_pin is not None
            self.assertEqual(opened.city, "Orlando")
            self.assertEqual(opened.state, "FL")
            self.assertEqual(opened.status, "found")
            self.assertEqual(opened.pin_rule, "manual")
            self.assertEqual(opened.latitude, 27.9506)
            self.assertEqual(opened.longitude, -82.4572)
            self.assertIsNone(opened.provider)
            self.assertIsNone(opened.place_id)
            self.assertIsNone(opened.formatted_address)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))
            self.assertEqual(plain.status, "miss")
            self.assertIsNone(plain.latitude)
            self.assertIsNone(plain.longitude)
            self.assertEqual(plain.pin_rule, "miss")
            self.assertEqual(plain.city, "Tampa")
            self.assertEqual(plain.state, "FL")
            self.assertEqual(atlanta_pin.status, "miss")
            self.assertIsNone(atlanta_pin.latitude)
            self.assertEqual(atlanta_pin.pin_rule, "miss")
            self.assertEqual(atlanta_pin.city, "Tampa")
            self.assertEqual(atlanta_pin.state, "FL")
            self.assertEqual(jennings.city, "Tampa")
            self.assertEqual(jennings.state, "FL")
            self.assertEqual(jennings.latitude, 27.9506)
            self.assertEqual(jennings.pin_rule, "manual")
            self.assertEqual(miami.latitude, 27.9506)
            self.assertEqual(miami.city, "Tampa")
            self.assertEqual(blank_pin.city, "")
            self.assertEqual(blank_pin.state, "")
            self.assertEqual(blank_pin.latitude, 27.9506)
            self.assertEqual(blank_pin.pin_rule, "manual")
            self.assertEqual(blank_pin.status, "found")
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Blank Park - Field 1/Turf", "Austin", "TX")))
            self.assertIsNone(somers)
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "ECNL Only - Field 1/Turf")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 2)
            self.assertEqual(ecnl.away_score, 1)

    def test_apply_rejects_a_street_that_was_stored_with_coordinates(self) -> None:
        plain = self._live("Probe Plain Park")
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": plain.venue_key,
                            "name": plain.name,
                            "top_hit_name": "Probe Plain Park Drive",
                            "formatted_address": "Probe Plain Park Drive, Tampa, FL 33601, United States",
                            "hit_city": "Tampa",
                            "hit_state": "FL",
                            "latitude": 27.9506,
                            "longitude": -82.4572,
                            "geocode_kind": "venue",
                            "skipped": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        before_games, _pins = self._stored()
        with patch("app.google_places.httpx.post", side_effect=AssertionError("places")), patch("sys.stdout"):
            with Session(self.engine) as session:
                self.assertEqual(name_only.apply_snapshot(session, self.snapshot), 0)
        games, _pins = self._stored()
        self.assertEqual(games, before_games)
        with Session(self.engine) as session:
            cleared = session.get(VenueFieldPoint, plain.venue_key)
            assert cleared is not None
            self.assertEqual(cleared.status, "miss")
            self.assertIsNone(cleared.latitude)
            self.assertIsNone(cleared.longitude)
            self.assertEqual(cleared.pin_rule, "miss")
            self.assertEqual(cleared.city, "Tampa")
            self.assertEqual(cleared.state, "FL")

    def test_apply_leaves_a_pin_when_places_was_unavailable(self) -> None:
        plain = self._live("Probe Plain Park")
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": False,
                    "complexes": [
                        {
                            "venue_key": plain.venue_key,
                            "name": plain.name,
                            "skip_reason": "lookup unavailable",
                            "skipped": True,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with patch("app.google_places.httpx.post", side_effect=AssertionError("places")):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    name_only.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        with Session(self.engine) as session:
            manual = session.get(VenueFieldPoint, plain.venue_key)
            assert manual is not None
            self.assertEqual(manual.latitude, 30.1)
            self.assertEqual(manual.pin_rule, "manual")
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": plain.venue_key,
                            "name": plain.name,
                            "skip_reason": "lookup unavailable",
                            "skipped": True,
                            "latitude": None,
                            "longitude": None,
                            "top_hit_name": "",
                            "formatted_address": "",
                            "hit_city": "",
                            "hit_state": "",
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        with (
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(name_only.apply_snapshot(session, self.snapshot), 0)
        self.assertIn(f"leave\t{plain.name}\t{plain.city}\t{plain.state}", "".join(lines))
        with Session(self.engine) as session:
            manual = session.get(VenueFieldPoint, plain.venue_key)
            assert manual is not None
            self.assertEqual(manual.latitude, 30.1)
            self.assertEqual(manual.longitude, -81.5)
            self.assertEqual(manual.pin_rule, "manual")
            self.assertEqual(manual.status, "found")

    def test_apply_rolls_back_when_a_game_row_changes(self) -> None:
        opened = self._live("Probe Open Park")
        self.snapshot.write_text(
            json.dumps(
                {
                    "complete": True,
                    "complexes": [
                        {
                            "venue_key": opened.venue_key,
                            "name": opened.name,
                            "top_hit_name": "Probe Open Park",
                            "formatted_address": "Probe Open Park, Tampa, FL 33601, United States",
                            "hit_city": "Tampa",
                            "hit_state": "FL",
                            "latitude": 27.9506,
                            "longitude": -82.4572,
                            "geocode_kind": "venue",
                            "skipped": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        calls = {"n": 0}
        real_rows = name_only._game_rows

        def changed(session: Session):
            calls["n"] += 1
            rows = real_rows(session)
            if calls["n"] >= 2:
                return [*rows, ("changed",)]
            return rows

        before_games, before_pins = self._stored()
        with patch.object(name_only, "_game_rows", side_effect=changed):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    name_only.apply_snapshot(session, self.snapshot)
        self.assertIn("Nothing was saved", str(caught.exception))
        games, pins = self._stored()
        self.assertEqual(games, before_games)
        self.assertEqual(pins, before_pins)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, opened.venue_key))
            orlando = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe Open Park - Field 2")).one()
            self.assertEqual(orlando.city, "Orlando")
            self.assertEqual(orlando.state, "FL")

    def _live(self, name: str) -> name_only.ComplexTarget:
        with Session(self.engine) as session:
            rows = name_only.load_targets(session)
        return next(row for row in rows if row.name == name)

    def _write_dry_run_snapshot(self) -> None:
        def fake(text: str, *, city: str = "", state: str = "") -> SoccerComplexHit | None:
            if text == "Probe Open Park":
                return _hit("Probe Open Park", "FL", address="Probe Open Park, Tampa, FL 33601, United States", city="Tampa")
            if text == "Probe Plain Park":
                return _hit(
                    "Probe Plain Park Drive",
                    "FL",
                    address="Probe Plain Park Drive, Tampa, FL 33601, United States",
                    city="Tampa",
                )
            if text == "Atlanta United Training Ground - 5":
                return _hit(
                    "Atlanta United Training Ground - 5",
                    "GA",
                    address="Atlanta United Training Ground - 5, Marietta, GA 30060, United States",
                    city="Marietta",
                )
            if text == "Jennings Park - Field 1/Turf":
                return _hit("Jennings Park", "FL", address="Jennings Park, Tampa, FL 33601, United States", city="Tampa")
            if text == "Miami Dade College - Kendall Campus":
                return _hit(
                    "Miami Dade College - Kendall Campus",
                    "FL",
                    address="Miami Dade College - Kendall Campus, Tampa, FL 33101, United States",
                    city="Tampa",
                )
            if text == "Blank Park - Field 1/Turf":
                return _hit(
                    "Blank Park - Field 1/Turf",
                    "TX",
                    address="Blank Park - Field 1/Turf, Austin, TX 78701, United States",
                    city="Austin",
                )
            if text == "Somers Point":
                return _hit(
                    "Somers Point",
                    "NJ",
                    address="Somers Point, NJ 08244, United States",
                    city="Somers Point",
                    kind="city",
                )
            return None

        with (
            patch.object(name_only, "lookup_places_text", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout"),
        ):
            with Session(self.engine) as session:
                session.commit = _forbid_commit
                self.assertEqual(name_only.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)


def _forbid_commit() -> None:
    raise AssertionError("commit")


if __name__ == "__main__":
    unittest.main()
