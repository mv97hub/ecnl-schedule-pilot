"""Dry-run MLS pins through the Places API (New). Places and database writes stay mocked or local."""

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

from app.field_gaps import mls_city_complexes
from app.google_places import FIELD_MASK, SEARCH_URL, PlacesUnavailable, clear_city_cache, lookup_mls_complex, place_skip_reason
from app.locations import make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import SoccerComplexHit, names_match, states_match

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dry_run_mls_places_pins.py"
PLACES_SOURCE = Path(__file__).resolve().parents[1] / "app" / "google_places.py"
FAKE_KEY = "unit-test-google-maps-key-not-a-secret"


def _load_script():
    spec = importlib.util.spec_from_file_location("dry_run_mls_places_pins", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _hit(
    name: str = "Probe Open Park",
    state: str = "FL",
    *,
    address: str = "100 Kickoff Way, Tampa, FL 33601, United States",
    kind: str = "venue",
    city: str = "Tampa",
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


def _place(
    name: str,
    city: str,
    state: str,
    hit_name: str,
    address: str,
    hit_state: str,
    kind: str,
) -> dict:
    return {
        "name": name,
        "city": city,
        "state": state,
        "top_hit_name": hit_name,
        "formatted_address": address,
        "hit_state": hit_state,
        "geocode_kind": kind,
    }


class SourceGuardTests(unittest.TestCase):
    def test_the_key_is_read_only_from_the_server_variable(self) -> None:
        for path in (SCRIPT, PLACES_SOURCE):
            source = path.read_text(encoding="utf-8")
            self.assertIn("GOOGLE_MAPS_API_KEY", source)
            self.assertNotIn('os.environ.get("NEXT_PUBLIC_', source)
            self.assertNotIn('os.environ.get("EXPO_PUBLIC_', source)
            self.assertNotIn("os.environ[\"NEXT_PUBLIC_", source)
            self.assertNotIn("os.environ[\"EXPO_PUBLIC_", source)
        self.assertNotIn("routers.teams", SCRIPT.read_text(encoding="utf-8"))
        self.assertNotIn("list_teams", SCRIPT.read_text(encoding="utf-8"))


class PlaceNameTests(unittest.TestCase):
    def test_a_street_trail_town_or_other_city_is_not_the_complex(self) -> None:
        self.assertTrue(names_match("Florham Park", "Florham Park Drive"))
        self.assertFalse(states_match("FL", "Georgia"))
        self.assertFalse(states_match("FL", ""))
        self.assertTrue(states_match("FL", "Florida"))
        cases = [
            (
                "voigt trail",
                _place(
                    "Voigt Soccer Park SunAnt",
                    "Brookfield",
                    "WI",
                    "Soccer Park Trail",
                    "Soccer Park Trail, Union Grove, WI 53182, United States",
                    "WI",
                    "venue",
                ),
                "street or trail",
            ),
            (
                "wsfs town",
                _place(
                    "WSFS Bank SportsPlex",
                    "Somers Point",
                    "NJ",
                    "Somers Point",
                    "Somers Point, NJ 08244, United States",
                    "NJ",
                    "city",
                ),
                "town or city center",
            ),
            (
                "somers point itself",
                _place(
                    "Somers Point",
                    "Somers Point",
                    "NJ",
                    "Somers Point",
                    "Somers Point, NJ 08244, United States",
                    "NJ",
                    "venue",
                ),
                "town or city center",
            ),
            (
                "north salt lake center",
                _place(
                    "Zion's Bank Indoor West",
                    "North Salt Lake",
                    "UT",
                    "North Salt Lake City Center",
                    "North Salt Lake City Center, North Salt Lake, UT 84054, United States",
                    "UT",
                    "venue",
                ),
                "town or city center",
            ),
            (
                "florham drive",
                _place(
                    "Florham Park",
                    "Austin",
                    "TX",
                    "Florham Park Drive",
                    "Florham Park Drive, Austin, TX 78731, United States",
                    "TX",
                    "venue",
                ),
                "street or trail",
            ),
            (
                "woodland pregnall",
                _place(
                    "Woodland High School",
                    "Charleston",
                    "SC",
                    "Woodland High School",
                    "Woodland High School, Pregnall, SC 29445, United States",
                    "SC",
                    "venue",
                ),
                "different city",
            ),
            (
                "other complex",
                _place(
                    "Probe Open Park",
                    "Tampa",
                    "FL",
                    "Somewhere Else",
                    "Somewhere Else, Tampa, FL 33601, United States",
                    "FL",
                    "venue",
                ),
                "different place",
            ),
            (
                "brookfield complex",
                _place(
                    "Brookfield Soccer Complex",
                    "Brookfield",
                    "WI",
                    "Brookfield Soccer Complex",
                    "Brookfield Soccer Complex, 1000 Soccer Park Dr, Brookfield, WI 53045, United States",
                    "WI",
                    "venue",
                ),
                None,
            ),
        ]
        for label, row, expected in cases:
            with self.subTest(label):
                self.assertEqual(place_skip_reason(row), expected)


class _Response:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self.status_code = status
        self._payload = payload
        self.text = FAKE_KEY

    def json(self) -> dict:
        if self.status_code >= 400:
            raise AssertionError(FAKE_KEY)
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


def _complex_payload(name: str, state_short: str, state_long: str, *, types: list[str] | None = None, extra: dict | None = None) -> dict:
    first = {
        "id": "places/hidden",
        "displayName": {"text": name, "languageCode": "en"},
        "formattedAddress": f"{name}, Tampa, FL 33601, USA",
        "types": types or ["sports_complex", "point_of_interest", "establishment"],
        "location": {"latitude": 27.9506, "longitude": -82.4572},
        "addressComponents": [
            {"longText": "Tampa", "shortText": "Tampa", "types": ["locality", "political"]},
            {"longText": state_long, "shortText": state_short, "types": ["administrative_area_level_1", "political"]},
        ],
    }
    places = [first]
    if extra is not None:
        places.append(extra)
    return {"places": places}


class PlacesRequestTests(unittest.TestCase):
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

    def test_the_first_place_is_biased_to_the_city_and_the_key_stays_in_the_header(self) -> None:
        calls: list[dict] = []

        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            self.assertEqual(url, SEARCH_URL)
            self.assertNotIn("?", url)
            self.assertIsNone(kwargs.get("params"))
            self.assertEqual(timeout, 12.0)
            assert headers is not None and json is not None
            self.assertEqual(headers["X-Goog-Api-Key"], FAKE_KEY)
            self.assertEqual(headers["X-Goog-FieldMask"], FIELD_MASK)
            self.assertNotIn(" ", headers["X-Goog-FieldMask"])
            self.assertNotIn(FAKE_KEY, __import__("json").dumps(json))
            self.assertNotIn("key", json)
            calls.append(json)
            if json["textQuery"] == "Tampa, FL":
                return _Response(_city_payload())
            later = {
                "displayName": {"text": "Later Florida Park", "languageCode": "en"},
                "formattedAddress": "Later Florida Park, Tampa, FL 33602, USA",
                "types": ["park", "point_of_interest"],
                "location": {"latitude": 27.96, "longitude": -82.45},
                "addressComponents": [
                    {"longText": "Florida", "shortText": "FL", "types": ["administrative_area_level_1", "political"]},
                    {"longText": "Tampa", "shortText": "Tampa", "types": ["locality", "political"]},
                ],
            }
            return _Response(_complex_payload("Wrong State Park", "GA", "Georgia", extra=later))

        with patch("app.google_places.httpx.post", side_effect=fake):
            hit = lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        self.assertEqual(calls[0]["textQuery"], "Tampa, FL")
        self.assertEqual(calls[0]["pageSize"], 1)
        self.assertEqual(calls[0]["includedType"], "locality")
        self.assertIs(calls[0]["strictTypeFiltering"], True)
        self.assertEqual(calls[1]["textQuery"], "Probe Open Park, Tampa, FL, soccer")
        self.assertEqual(calls[1]["pageSize"], 1)
        self.assertNotIn("includedType", calls[1])
        self.assertNotIn("locationRestriction", calls[1])
        bias = calls[1]["locationBias"]["circle"]
        self.assertEqual(bias["center"], {"latitude": 27.95, "longitude": -82.46})
        self.assertEqual(bias["radius"], 50000.0)
        assert hit is not None
        self.assertEqual(hit.name, "Wrong State Park")
        self.assertEqual(hit.state, "GA")
        self.assertNotEqual(hit.name, "Later Florida Park")
        self.assertIsNone(hit.place_id)

    def test_a_full_state_name_is_kept_and_a_missing_component_stays_blank(self) -> None:
        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert json is not None
            if json["textQuery"] == "Tampa, FL":
                return _Response(_city_payload())
            return _Response(
                {
                    "places": [
                        {
                            "displayName": {"text": "Probe Open Park", "languageCode": "en"},
                            "formattedAddress": "Probe Open Park, Tampa, FL 33601, USA",
                            "types": ["sports_complex", "establishment"],
                            "location": {"latitude": 27.9506, "longitude": -82.4572},
                            "addressComponents": [
                                {"longText": "Tampa", "shortText": "Tampa", "types": ["locality", "political"]},
                                {"longText": "Florida", "types": ["administrative_area_level_1", "political"]},
                            ],
                        }
                    ]
                }
            )

        with patch("app.google_places.httpx.post", side_effect=fake):
            named = lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        assert named is not None
        self.assertEqual(named.state, "Florida")
        self.assertTrue(states_match("FL", named.state))
        clear_city_cache()

        def blank_state(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert json is not None
            if json["textQuery"] == "Tampa, FL":
                return _Response(_city_payload())
            return _Response(
                {
                    "places": [
                        {
                            "displayName": {"text": "Probe Open Park", "languageCode": "en"},
                            "formattedAddress": "Probe Open Park, Tampa, FL 33601, USA",
                            "types": ["locality", "political"],
                            "location": {"latitude": 27.9506, "longitude": -82.4572},
                            "addressComponents": [
                                {"longText": "Tampa", "shortText": "Tampa", "types": ["locality", "political"]},
                            ],
                        }
                    ]
                }
            )

        with patch("app.google_places.httpx.post", side_effect=blank_state):
            blank = lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        assert blank is not None
        self.assertEqual(blank.state, "")
        self.assertEqual(blank.kind, "city")
        self.assertFalse(states_match("FL", blank.state))

    def test_a_wrong_state_city_is_not_used_as_the_bias(self) -> None:
        calls: list[dict] = []

        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert json is not None
            calls.append(json)
            if json["textQuery"] == "Tampa, FL":
                return _Response(_complex_payload("Tampa", "GA", "Georgia", types=["locality", "political"]))
            return _Response(_complex_payload("Probe Open Park", "FL", "Florida"))

        with patch("app.google_places.httpx.post", side_effect=fake):
            hit = lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        self.assertNotIn("locationBias", calls[1])
        assert hit is not None
        self.assertEqual(hit.state, "FL")

    def test_one_city_is_looked_up_once(self) -> None:
        queries: list[str] = []

        def fake(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            assert json is not None
            queries.append(json["textQuery"])
            if json["textQuery"] == "Tampa, FL":
                return _Response(_city_payload())
            return _Response(_complex_payload(json["textQuery"], "FL", "Florida"))

        with patch("app.google_places.httpx.post", side_effect=fake):
            lookup_mls_complex("Probe Open Park", "Tampa", "FL")
            lookup_mls_complex("Probe Manual Park", "Tampa", "FL")
        self.assertEqual(queries.count("Tampa, FL"), 1)

    def test_a_failed_call_does_not_raise_the_key(self) -> None:
        def denied(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            return _Response({}, status=403)

        with patch("app.google_places.httpx.post", side_effect=denied):
            with self.assertRaises(PlacesUnavailable) as caught:
                lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        self.assertEqual(caught.exception.args, ())
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn(FAKE_KEY, repr(caught.exception))

        def explode(url: str, headers: dict | None = None, json: dict | None = None, timeout: float | None = None, **kwargs):
            raise RuntimeError(FAKE_KEY)

        clear_city_cache()
        with patch("app.google_places.httpx.post", side_effect=explode):
            with self.assertRaises(PlacesUnavailable) as caught:
                lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        self.assertEqual(caught.exception.args, ())
        self.assertIsNone(caught.exception.__cause__)
        self.assertNotIn(FAKE_KEY, repr(caught.exception))

    def test_a_public_variable_is_not_the_key(self) -> None:
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        os.environ["NEXT_PUBLIC_GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        os.environ["EXPO_PUBLIC_GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        try:
            with patch("app.google_places.httpx.post", side_effect=AssertionError("places")):
                with self.assertRaises(PlacesUnavailable):
                    lookup_mls_complex("Probe Open Park", "Tampa", "FL")
        finally:
            os.environ.pop("NEXT_PUBLIC_GOOGLE_MAPS_API_KEY", None)
            os.environ.pop("EXPO_PUBLIC_GOOGLE_MAPS_API_KEY", None)
            os.environ["GOOGLE_MAPS_API_KEY"] = FAKE_KEY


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
                name="Probe Dry Home",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Dry",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            mls_away = ScheduleTeam(
                name="Probe Dry Away",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Dry",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            ecnl_home = ScheduleTeam(
                name="Probe Dry ECNL Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe Dry",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            ecnl_away = ScheduleTeam(
                name="Probe Dry ECNL Away",
                age_group="U14",
                tier="ECNL",
                conference="Probe Dry",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add_all([mls_home, mls_away, ecnl_home, ecnl_away])
            session.flush()
            session.add_all(
                [
                    self._game(mls_home, mls_away, "Probe Open Park - Field 1", "mls-assist", "Tampa", "FL", kick, 2, 1),
                    self._game(mls_home, mls_away, "Probe Open Park - Field 2", "mls-assist", "Tampa", "FL", kick, 3, 0),
                    self._game(ecnl_home, ecnl_away, "Probe Open Park - Field 1", "athleteone", "Tampa", "FL", kick, 4, 4),
                    self._game(mls_home, mls_away, "Probe Miss Park", "mls-assist", "Tampa", "FL", kick, 1, 0),
                    self._game(mls_home, mls_away, "Probe Manual Park", "mls-assist", "Tampa", "FL", kick, 5, 2),
                    self._game(mls_home, mls_away, "TBD", "mls-assist", "Tampa", "FL", kick, 0, 0),
                    self._game(mls_home, mls_away, "Probe Blank Park", "mls-assist", "", "", kick, 1, 1),
                    self._game(ecnl_home, ecnl_away, "Probe ECNL Only Park", "athleteone", "Tampa", "FL", kick, 6, 1),
                ]
            )
            session.add_all(
                [
                    VenueFieldPoint(
                        venue_key=make_venue_key("Probe Miss Park", "Tampa", "FL"),
                        venue_name="Probe Miss Park",
                        city="Tampa",
                        state="FL",
                        status="miss",
                        pin_rule="miss",
                        fetched_at=kick,
                    ),
                    VenueFieldPoint(
                        venue_key=make_venue_key("Probe Manual Park", "Tampa", "FL"),
                        venue_name="Probe Manual Park",
                        city="Tampa",
                        state="FL",
                        status="found",
                        latitude=30.1,
                        longitude=-81.5,
                        provider="geoapify",
                        place_id="old-place",
                        formatted_address="Old pin, Tampa, FL",
                        geocode_kind="manual",
                        pin_rule="manual",
                        fetched_at=kick,
                    ),
                ]
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / "mls-places-complex-pins-test.json"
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
        home_score: int,
        away_score: int,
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
            field_name="Keep Me",
        )

    def _games(self, session: Session) -> list[tuple]:
        return script._game_rows(session)

    def _add_mls_complex(self, venue: str, city: str = "Tampa", state: str = "FL") -> None:
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            home = session.scalars(select(ScheduleTeam).where(ScheduleTeam.name == "Probe Dry Home")).one()
            away = session.scalars(select(ScheduleTeam).where(ScheduleTeam.name == "Probe Dry Away")).one()
            session.add(self._game(home, away, venue, "mls-assist", city, state, kick, 1, 0))
            session.commit()

    def _pin(self, name: str, city: str, state: str, latitude: float, longitude: float, **overrides: object) -> None:
        pin = VenueFieldPoint(
            venue_key=make_venue_key(name, city, state),
            venue_name=name,
            city=city,
            state=state,
            status="found",
            latitude=latitude,
            longitude=longitude,
            geocode_kind="manual",
            pin_rule="admin",
            fetched_at=datetime(2026, 9, 2, tzinfo=UTC),
        )
        for field, value in overrides.items():
            setattr(pin, field, value)
        with Session(self.engine) as session:
            session.add(pin)
            session.commit()

    def _matching(self, name: str, city: str, state: str) -> SoccerComplexHit:
        return _hit(
            name,
            state,
            address=f"{name}, {city}, {state} 33601, United States",
            city=city,
        )

    def test_dry_run_looks_up_pinned_complexes_and_writes_no_pin(self) -> None:
        calls: list[str] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append(name)
            return self._matching(name, city, state)

        with Session(self.engine) as session:
            before = self._games(session)
            listed = mls_city_complexes(session)
        self.assertEqual([row.name for row in listed], ["Probe Manual Park", "Probe Miss Park", "Probe Open Park"])
        self.assertEqual(listed[2].game_count, 2)

        with (
            patch.object(script, "lookup_mls_complex", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["Probe Blank Park", "Probe Manual Park", "Probe Miss Park", "Probe Open Park"])
        printed = "".join(lines)
        self.assertIn(
            "replace\tProbe Manual Park\tTampa\tFL\t1\tProbe Manual Park\tProbe Manual Park, Tampa, FL 33601, United States\tFL\t27.950600\t-82.457200",
            printed,
        )
        self.assertIn(
            "save\tProbe Open Park\tTampa\tFL\t2\tProbe Open Park\tProbe Open Park, Tampa, FL 33601, United States\tFL\t27.950600\t-82.457200",
            printed,
        )
        self.assertIn("Dry run. No pins written.", printed)
        self.assertNotIn(FAKE_KEY, printed)
        self.assertNotIn("--apply", printed)
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(payload["complete"])
        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["provider"], "google-places")
        self.assertEqual(
            payload["counts"],
            {"candidates": 4, "hits": 4, "skipped": 0, "misses": 0, "replace": 2, "remove": 0},
        )
        by_name = {row["name"]: row for row in payload["complexes"]}
        blank = by_name["Probe Blank Park"]
        self.assertTrue(blank["blank_city"])
        self.assertEqual(blank["city"], "Tampa")
        self.assertEqual(blank["state"], "FL")
        self.assertEqual(blank["stored_city"], "")
        self.assertEqual(blank["stored_state"], "")
        self.assertEqual(blank["action"], "save")
        self.assertEqual(blank["home_team"], "Probe Dry Home")
        self.assertEqual(blank["query"], "Probe Blank Park, Tampa, FL, soccer")
        self.assertEqual(by_name["Probe Manual Park"]["action"], "replace")
        self.assertEqual(by_name["Probe Manual Park"]["existing_latitude"], 30.1)
        self.assertTrue(by_name["Probe Miss Park"]["had_pin"])
        self.assertEqual(by_name["Probe Open Park"]["action"], "save")
        self.assertFalse(by_name["Probe Open Park"]["had_pin"])
        self.assertEqual(by_name["Probe Open Park"]["query"], "Probe Open Park, Tampa, FL, soccer")
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text(encoding="utf-8"))
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            blank_game = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe Blank Park")).one()
            self.assertEqual(blank_game.city, "")
            self.assertEqual(blank_game.state, "")
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Blank Park", "", "")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
            assert manual is not None and miss is not None
            self.assertEqual(manual.latitude, 30.1)
            self.assertEqual(manual.longitude, -81.5)
            self.assertEqual(manual.pin_rule, "manual")
            self.assertEqual(manual.provider, "geoapify")
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)

    def test_apply_replaces_a_matching_pin_and_removes_one_that_does_not_name_the_complex(self) -> None:
        self._add_mls_complex("Florham Park", "Austin", "TX")
        self._add_mls_complex("Coastal Park", "Tampa", "FL")
        self._pin("Florham Park", "Austin", "TX", 30.35, -97.75)
        self._pin("Coastal Park", "Tampa", "FL", 33.75, -84.39)

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            if name == "Florham Park":
                return _hit(
                    "Florham Park Drive",
                    "TX",
                    address="Florham Park Drive, Austin, TX 78731, United States",
                    city="Austin",
                )
            if name == "Coastal Park":
                return _hit(
                    "Coastal Park",
                    "Georgia",
                    address="Coastal Park, Tampa, FL 33601, United States",
                    city="Tampa",
                )
            if name == "Probe Miss Park":
                return _hit(
                    "Probe Miss Park",
                    "",
                    address="Probe Miss Park, Tampa, FL 33601, United States",
                    city="Tampa",
                )
            return self._matching(name, city, state)

        with (
            patch.object(script, "lookup_mls_complex", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                before = self._games(session)
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        by_name = {row["name"]: row for row in payload["complexes"]}
        self.assertEqual(by_name["Florham Park"]["action"], "remove")
        self.assertEqual(by_name["Florham Park"]["skip_reason"], "street or trail")
        self.assertIsNone(by_name["Florham Park"]["latitude"])
        self.assertEqual(by_name["Coastal Park"]["action"], "remove")
        self.assertEqual(by_name["Coastal Park"]["hit_state"], "Georgia")
        self.assertIsNone(by_name["Coastal Park"]["latitude"])
        self.assertEqual(by_name["Probe Miss Park"]["action"], "remove")
        self.assertEqual(by_name["Probe Manual Park"]["action"], "replace")
        self.assertEqual(by_name["Probe Open Park"]["action"], "save")
        with Session(self.engine) as session:
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            assert manual is not None
            self.assertEqual(manual.latitude, 30.1)
        with (
            patch.object(script, "lookup_mls_complex", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            opened = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
            assert opened is not None and manual is not None and miss is not None
            self.assertEqual(opened.pin_rule, "manual")
            self.assertEqual(opened.status, "found")
            self.assertIsNone(opened.provider)
            self.assertIsNone(opened.place_id)
            self.assertIsNone(opened.formatted_address)
            self.assertEqual(opened.latitude, 27.9506)
            self.assertEqual(opened.longitude, -82.4572)
            self.assertEqual(manual.latitude, 27.9506)
            self.assertEqual(manual.longitude, -82.4572)
            self.assertEqual(manual.pin_rule, "manual")
            self.assertIsNone(manual.provider)
            self.assertIsNone(manual.place_id)
            self.assertIsNone(manual.formatted_address)
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)
            self.assertIsNone(miss.longitude)
            self.assertEqual(miss.pin_rule, "miss")
            florham = session.get(VenueFieldPoint, make_venue_key("Florham Park", "Austin", "TX"))
            coastal = session.get(VenueFieldPoint, make_venue_key("Coastal Park", "Tampa", "FL"))
            assert florham is not None and coastal is not None
            self.assertEqual(florham.status, "miss")
            self.assertIsNone(florham.latitude)
            self.assertIsNone(florham.longitude)
            self.assertEqual(florham.pin_rule, "miss")
            self.assertEqual(coastal.status, "miss")
            self.assertIsNone(coastal.latitude)
            self.assertEqual(coastal.pin_rule, "miss")
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 6)
            self.assertEqual(ecnl.away_score, 1)
            self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")
            blank_game = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe Blank Park")).one()
            self.assertEqual(blank_game.city, "")
            self.assertEqual(blank_game.state, "")
            blank_pin = session.get(VenueFieldPoint, make_venue_key("Probe Blank Park", "", ""))
            assert blank_pin is not None
            self.assertEqual(blank_pin.city, "")
            self.assertEqual(blank_pin.state, "")
            self.assertEqual(blank_pin.latitude, 27.9506)
            self.assertEqual(blank_pin.pin_rule, "manual")
            self.assertEqual(blank_pin.status, "found")

    def test_apply_leaves_a_pin_when_places_was_unavailable(self) -> None:
        def explode(name: str, city: str, state: str):
            raise PlacesUnavailable()

        with (
            patch.object(script, "lookup_mls_complex", side_effect=explode),
            patch.object(script.time, "sleep", return_value=None),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertFalse(payload["complete"])
        self.assertEqual(payload["complexes"][0]["name"], "Probe Blank Park")
        self.assertEqual(payload["complexes"][0]["action"], "leave")
        self.assertEqual(payload["complexes"][0]["skip_reason"], "lookup unavailable")
        self.assertIsNone(payload["complexes"][0]["latitude"])
        with (
            patch.object(script, "lookup_mls_complex", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        with Session(self.engine) as session:
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            assert manual is not None
            self.assertEqual(manual.latitude, 30.1)
            self.assertEqual(manual.pin_rule, "manual")

    def test_a_later_run_continues_after_the_unavailable_complex(self) -> None:
        calls: list[str] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append(name)
            if name == "Probe Miss Park":
                raise PlacesUnavailable()
            return self._matching(name, city, state)

        with (
            patch.object(script, "lookup_mls_complex", side_effect=fake),
            patch.object(script.time, "sleep", return_value=None),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        self.assertEqual(calls, ["Probe Blank Park", "Probe Manual Park", *["Probe Miss Park"] * 4])
        printed = "".join(lines)
        self.assertIn("The next run continues after Probe Miss Park.", printed)
        self.assertIn(f"Resume with: {script.RESUME_COMMAND}", printed)
        self.assertNotIn("--apply", printed)
        calls.clear()
        with (
            patch.object(script, "lookup_mls_complex", side_effect=fake),
            patch.object(script.time, "sleep", return_value=None),
        ):
            with Session(self.engine) as session:
                before = self._games(session)
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(calls, ["Probe Open Park"])
        finished = json.loads(self.snapshot.read_text(encoding="utf-8"))
        self.assertTrue(finished["complete"])
        self.assertEqual(
            [row["name"] for row in finished["complexes"]],
            ["Probe Blank Park", "Probe Manual Park", "Probe Miss Park", "Probe Open Park"],
        )
        missed = finished["complexes"][2]
        self.assertEqual(missed["action"], "leave")
        self.assertEqual(missed["skip_reason"], "lookup unavailable")
        with (
            patch.object(script, "lookup_mls_complex", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
            opened = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            assert manual is not None and miss is not None and opened is not None
            self.assertEqual(manual.latitude, 27.9506)
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)
            self.assertEqual(miss.pin_rule, "miss")
            self.assertEqual(opened.latitude, 27.9506)
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.home_score, 6)

    def test_apply_rejects_a_street_that_was_stored_with_coordinates(self) -> None:
        payload = {
            "complete": True,
            "complexes": [
                {
                    "venue_key": make_venue_key("Probe Manual Park", "Tampa", "FL"),
                    "name": "Probe Manual Park",
                    "city": "Tampa",
                    "state": "FL",
                    "top_hit_name": "Florham Park Drive",
                    "formatted_address": "Florham Park Drive, Tampa, FL 33601, United States",
                    "hit_state": "FL",
                    "latitude": 27.9506,
                    "longitude": -82.4572,
                    "geocode_kind": "venue",
                    "skipped": False,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with patch("app.google_places.httpx.post", side_effect=AssertionError("places")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            cleared = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            assert cleared is not None
            self.assertEqual(cleared.status, "miss")
            self.assertIsNone(cleared.latitude)
            self.assertIsNone(cleared.longitude)
            self.assertEqual(cleared.pin_rule, "miss")
            self.assertIsNone(cleared.provider)
            self.assertIsNone(cleared.formatted_address)
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
            assert miss is not None
            self.assertEqual(miss.status, "miss")

    def test_apply_rolls_back_when_a_game_row_changes(self) -> None:
        payload = {
            "complete": True,
            "complexes": [
                {
                    "venue_key": make_venue_key("Probe Open Park", "Tampa", "FL"),
                    "name": "Probe Open Park",
                    "city": "Tampa",
                    "state": "FL",
                    "top_hit_name": "Probe Open Park",
                    "formatted_address": "Probe Open Park, Tampa, FL 33601, United States",
                    "hit_state": "FL",
                    "latitude": 27.9506,
                    "longitude": -82.4572,
                    "geocode_kind": "venue",
                    "skipped": False,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        calls = {"n": 0}
        real_rows = script._game_rows

        def changed(session: Session):
            calls["n"] += 1
            rows = real_rows(session)
            if calls["n"] >= 2:
                return [*rows, ("changed",)]
            return rows

        with patch.object(script, "_game_rows", side_effect=changed):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("Nothing was saved", str(caught.exception))
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            assert manual is not None
            self.assertEqual(manual.latitude, 30.1)
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.home_score, 6)

    def test_blank_city_groups_use_the_home_city_and_leave_a_group_with_no_city(self) -> None:
        self._add_mls_complex("Probe Shared State Park", "", "GA")
        self._add_mls_complex("Probe Group Match Park", "", "GA")
        self._add_mls_complex("Probe Street Park", "", "")
        self._pin("Probe Shared State Park", "", "GA", 33.75, -84.39)
        self._pin("Probe Street Park", "", "", 28.0, -82.0)
        self._pin("Probe Orphan Park", "", "", 30.2, -81.2)
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            orphan = ScheduleTeam(
                name="Probe Orphan Home",
                age_group="U13",
                tier="MLS-NEXT",
                conference="Probe Dry",
                city="Tampa",
                state="FL",
                gender="boys",
                source="mls-assist",
            )
            away = session.scalars(select(ScheduleTeam).where(ScheduleTeam.name == "Probe Dry Away")).one()
            session.add(orphan)
            session.flush()
            session.add(self._game(orphan, away, "Probe Orphan Park", "mls-assist", "", "", kick, 1, 0))
            session.commit()
            before = self._games(session)

        calls: list[tuple[str, str, str]] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append((name, city, state))
            if name == "Probe Shared State Park":
                return self._matching(name, city, "FL")
            if name == "Probe Street Park":
                return _hit(
                    "Main Street",
                    state,
                    address=f"Main Street, {city}, {state} 33601, United States",
                    city=city,
                )
            return self._matching(name, city, state)

        with (
            patch.object(script, "lookup_mls_complex", side_effect=fake),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertIn(("Probe Shared State Park", "Tampa", "GA"), calls)
        self.assertIn(("Probe Group Match Park", "Tampa", "GA"), calls)
        self.assertIn(("Probe Street Park", "Tampa", "FL"), calls)
        self.assertNotIn("Probe Orphan Park", [name for name, _city, _state in calls])
        payload = json.loads(self.snapshot.read_text(encoding="utf-8"))
        by_name = {row["name"]: row for row in payload["complexes"]}
        orphan_row = by_name["Probe Orphan Park"]
        self.assertEqual(orphan_row["action"], "leave")
        self.assertEqual(orphan_row["skip_reason"], "no filled-city MLS home game for this team")
        self.assertEqual(orphan_row["query"], "")
        self.assertTrue(orphan_row["blank_city"])
        self.assertEqual(by_name["Probe Shared State Park"]["action"], "remove")
        self.assertEqual(by_name["Probe Shared State Park"]["skip_reason"], "different state")
        self.assertEqual(by_name["Probe Shared State Park"]["stored_city"], "")
        self.assertEqual(by_name["Probe Shared State Park"]["stored_state"], "GA")
        self.assertEqual(by_name["Probe Street Park"]["action"], "remove")
        self.assertEqual(by_name["Probe Street Park"]["skip_reason"], "street or trail")
        self.assertEqual(by_name["Probe Group Match Park"]["action"], "save")
        self.assertEqual(by_name["Probe Group Match Park"]["stored_city"], "")
        self.assertEqual(by_name["Probe Group Match Park"]["stored_state"], "GA")
        self.assertEqual(
            by_name["Probe Group Match Park"]["venue_key"],
            make_venue_key("Probe Group Match Park", "", "GA"),
        )
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
        with (
            patch.object(script, "lookup_mls_complex", side_effect=AssertionError("places")),
            patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            orphan_game = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe Orphan Park")).one()
            self.assertEqual(orphan_game.city, "")
            self.assertEqual(orphan_game.state, "")
            orphan_pin = session.get(VenueFieldPoint, make_venue_key("Probe Orphan Park", "", ""))
            assert orphan_pin is not None
            self.assertEqual(orphan_pin.latitude, 30.2)
            self.assertEqual(orphan_pin.longitude, -81.2)
            self.assertEqual(orphan_pin.status, "found")
            shared = session.get(VenueFieldPoint, make_venue_key("Probe Shared State Park", "", "GA"))
            assert shared is not None
            self.assertEqual(shared.status, "miss")
            self.assertIsNone(shared.latitude)
            self.assertEqual(shared.pin_rule, "miss")
            street = session.get(VenueFieldPoint, make_venue_key("Probe Street Park", "", ""))
            assert street is not None
            self.assertEqual(street.status, "miss")
            self.assertIsNone(street.latitude)
            self.assertEqual(street.pin_rule, "miss")
            matched = session.get(VenueFieldPoint, make_venue_key("Probe Group Match Park", "", "GA"))
            assert matched is not None
            self.assertEqual(matched.city, "")
            self.assertEqual(matched.state, "GA")
            self.assertEqual(matched.latitude, 27.9506)
            self.assertEqual(matched.pin_rule, "manual")
            self.assertEqual(matched.status, "found")
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Group Match Park", "Tampa", "GA")))
            match_game = session.scalars(
                select(ScheduleGame).where(ScheduleGame.venue_name == "Probe Group Match Park")
            ).one()
            self.assertEqual(match_game.city, "")
            self.assertEqual(match_game.state, "GA")

    def test_dry_run_refuses_to_look_up_without_the_server_key(self) -> None:
        os.environ.pop("GOOGLE_MAPS_API_KEY", None)
        os.environ["NEXT_PUBLIC_GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        os.environ["EXPO_PUBLIC_GOOGLE_MAPS_API_KEY"] = FAKE_KEY
        try:
            with (
                patch.object(script, "lookup_mls_complex", side_effect=AssertionError("places")),
                patch("app.google_places.httpx.post", side_effect=AssertionError("places")),
                patch("sys.stdout") as stdout,
            ):
                lines: list[str] = []
                stdout.write.side_effect = lambda text: lines.append(text)
                with Session(self.engine) as session:
                    code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
            self.assertEqual(code, 1)
            printed = "".join(lines)
            self.assertIn("GOOGLE_MAPS_API_KEY is not set", printed)
            self.assertNotIn(FAKE_KEY, printed)
            self.assertFalse(self.snapshot.exists())
        finally:
            os.environ.pop("NEXT_PUBLIC_GOOGLE_MAPS_API_KEY", None)
            os.environ.pop("EXPO_PUBLIC_GOOGLE_MAPS_API_KEY", None)

    def test_apply_flag_does_not_start_the_dry_run(self) -> None:
        seen: dict[str, object] = {}

        def fake_apply(session: Session, snapshot_path: Path) -> int:
            seen["session"] = session
            seen["path"] = snapshot_path
            return 0

        class _Session:
            def close(self) -> None:
                seen["closed"] = True

        fake = _Session()
        with (
            patch.object(script, "apply_snapshot", side_effect=fake_apply),
            patch.object(script, "dry_run", side_effect=AssertionError("lookup")),
            patch.object(script, "SessionLocal", return_value=fake),
        ):
            self.assertEqual(script.main(["--apply"]), 0)
        self.assertIs(seen["session"], fake)
        self.assertEqual(seen["path"], script.SNAPSHOT)
        self.assertTrue(seen["closed"])
        with (
            patch.object(script, "dry_run", return_value=0) as dry,
            patch.object(script, "apply_snapshot", side_effect=AssertionError("save")),
            patch.object(script, "SessionLocal", return_value=fake),
        ):
            self.assertEqual(script.main([]), 0)
        dry.assert_called_once()
        self.assertEqual(dry.call_args.kwargs["snapshot_path"], script.SNAPSHOT)


if __name__ == "__main__":
    unittest.main()
