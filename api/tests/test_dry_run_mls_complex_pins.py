"""Dry-run MLS complex lookups. Geoapify and the database writes stay mocked or local."""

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

from app.field_gaps import unpinned_mls_complexes
from app.locations import make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import (
    PlacesUnavailable,
    SoccerComplexHit,
    lookup_soccer_complex,
    names_match,
    reverse_geocode_place,
    soccer_complex_query,
    states_match,
)
from app import places

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dry_run_mls_complex_pins.py"
FAKE_KEY = "unit-test-geoapify-key-not-a-secret"


def _load_script():
    spec = importlib.util.spec_from_file_location("dry_run_mls_complex_pins", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _hit(name: str = "Probe Open Soccer Complex", state: str = "FL") -> SoccerComplexHit:
    return SoccerComplexHit(
        name=name,
        formatted_address="100 Kickoff Way, Tampa, FL 33601, United States",
        latitude=27.9506,
        longitude=-82.4572,
        place_id="a1b2c3d4e5f67890",
        kind="venue",
        state=state,
    )


class SoccerQueryTests(unittest.TestCase):
    def setUp(self) -> None:
        places._CITY_POINTS.clear()
        places._STATE_POINTS.clear()

    def test_full_state_names_match_the_code(self) -> None:
        self.assertTrue(states_match("FL", "Florida"))
        self.assertTrue(states_match("fl", "FL"))
        self.assertTrue(states_match("FL", "us-fl"))
        self.assertFalse(states_match("FL", "Georgia"))
        self.assertFalse(states_match("FL", ""))
        self.assertFalse(states_match("FL", None))

    def test_top_hit_is_biased_to_the_city_and_keeps_the_text_query(self) -> None:
        seen: list[tuple[str, str, object]] = []

        def fake(text: str, limit: str, bias=None):
            seen.append((text, limit, bias))
            if text == "Tampa, FL":
                return [
                    {
                        "city": "Tampa",
                        "state_code": "FL",
                        "result_type": "city",
                        "lat": 27.95,
                        "lon": -82.46,
                        "formatted": "Tampa, FL, United States",
                    }
                ]
            return [
                {
                    "name": "Probe Open Soccer Complex",
                    "lat": 27.9506,
                    "lon": -82.4572,
                    "formatted": "100 Kickoff Way, Tampa, FL 33601, United States",
                    "place_id": "a1b2c3d4e5f67890",
                    "result_type": "amenity",
                    "category": "sport.soccer",
                    "state_code": "fl",
                    "state": "Florida",
                    "city": "Tampa",
                },
                {
                    "name": "Later Row",
                    "lat": 1.0,
                    "lon": 2.0,
                    "formatted": "Later Row, Atlanta, GA, United States",
                    "result_type": "amenity",
                    "state_code": "GA",
                },
            ]

        with patch("app.places._geocode_rows", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            hit = lookup_soccer_complex("Probe Open Park", "Tampa", "FL")
        self.assertEqual(seen[0][0], "Tampa, FL")
        self.assertEqual(seen[1][0], "Probe Open Park, Tampa, FL, soccer")
        self.assertEqual(seen[1][0], soccer_complex_query("Probe Open Park", "Tampa", "FL"))
        self.assertEqual(seen[1][1], "1")
        self.assertEqual(seen[1][2], (27.95, -82.46))
        assert hit is not None
        self.assertEqual(hit.name, "Probe Open Soccer Complex")
        self.assertEqual(hit.formatted_address, "100 Kickoff Way, Tampa, FL 33601, United States")
        self.assertEqual(hit.latitude, 27.9506)
        self.assertEqual(hit.longitude, -82.4572)
        self.assertEqual(hit.state, "fl")
        self.assertTrue(states_match("FL", hit.state))

    def test_a_different_state_on_the_first_row_is_the_hit(self) -> None:
        def fake(text: str, limit: str, bias=None):
            if text == "Tampa, FL":
                return [
                    {
                        "city": "Tampa",
                        "state_code": "FL",
                        "result_type": "city",
                        "lat": 27.95,
                        "lon": -82.46,
                        "formatted": "Tampa, FL, United States",
                    }
                ]
            return [
                {
                    "name": "Wrong State Park",
                    "lat": 33.75,
                    "lon": -84.39,
                    "formatted": "1 Other Road, Atlanta, GA, United States",
                    "result_type": "amenity",
                    "state": "Georgia",
                },
                {
                    "name": "Later Florida Park",
                    "lat": 27.95,
                    "lon": -82.45,
                    "formatted": "Later Park, Tampa, FL, United States",
                    "state_code": "FL",
                    "result_type": "amenity",
                },
            ]

        with patch("app.places._geocode_rows", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            hit = lookup_soccer_complex("Probe Open Park", "Tampa", "FL")
        assert hit is not None
        self.assertEqual(hit.name, "Wrong State Park")
        self.assertEqual(hit.state, "Georgia")
        self.assertFalse(states_match("FL", hit.state))

    def test_an_unusable_top_row_is_a_miss(self) -> None:
        def fake(text: str, limit: str, bias=None):
            return [
                {"name": "Nope"},
                {
                    "name": "Later Park",
                    "lat": 27.95,
                    "lon": -82.45,
                    "formatted": "Later Park, Tampa, FL, United States",
                    "state_code": "FL",
                },
            ]

        with patch("app.places._geocode_rows", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            self.assertIsNone(lookup_soccer_complex("Probe Open Park", "Tampa", "FL"))

    def test_reverse_geocode_reads_the_place_at_the_coordinate(self) -> None:
        def fake(url: str, params: dict[str, str]) -> dict:
            self.assertEqual(url, places.REVERSE_URL)
            self.assertNotIn("text", params)
            self.assertEqual(params["lat"], "42.660000")
            self.assertEqual(params["lon"], "-88.050000")
            self.assertEqual(params["limit"], "1")
            return {
                "results": [
                    {
                        "name": "Soccer Park Trail",
                        "lat": 42.66,
                        "lon": -88.05,
                        "formatted": "Soccer Park Trail, Union Grove, WI 53182, United States",
                        "result_type": "street",
                        "state_code": "WI",
                        "city": "Union Grove",
                    }
                ]
            }

        with patch("app.places._get", side_effect=fake), patch("app.places._geocode_rows", side_effect=AssertionError("search")):
            hit = reverse_geocode_place(42.66, -88.05)
        assert hit is not None
        self.assertEqual(hit.name, "Soccer Park Trail")
        self.assertEqual(hit.formatted_address, "Soccer Park Trail, Union Grove, WI 53182, United States")
        self.assertEqual(hit.state, "WI")
        self.assertEqual(hit.kind, "place")
        self.assertEqual(hit.city, "Union Grove")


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


class PlaceNameTests(unittest.TestCase):
    def test_a_street_trail_town_or_other_city_is_not_the_complex(self) -> None:
        self.assertTrue(names_match("Florham Park", "Florham Park Drive"))
        self.assertTrue(names_match("Woodland High School", "Woodland High School"))
        self.assertTrue(names_match("Somers Point", "Somers Point"))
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
                "eastpointe circle",
                _place(
                    "Zion's Bank Indoor East",
                    "North Salt Lake",
                    "UT",
                    "Eastpointe Circle",
                    "Eastpointe Circle, North Salt Lake, UT 84054, United States",
                    "UT",
                    "venue",
                ),
                "street or trail",
            ),
            (
                "west 2600 west",
                _place(
                    "Zion's Bank Indoor West",
                    "Herriman",
                    "UT",
                    "West 2600 West",
                    "West 2600 West, Herriman, UT 84096, United States",
                    "UT",
                    "venue",
                ),
                "street or trail",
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
                "episcopal trail",
                _place(
                    "Episcopal",
                    "Alexandria",
                    "VA",
                    "Lancaster County Trail",
                    "Lancaster County Trail, Lancaster, VA 22503, United States",
                    "VA",
                    "venue",
                ),
                "street or trail",
            ),
            (
                "falzone lane",
                _place(
                    "Falzone",
                    "Manitowoc",
                    "WI",
                    "Field Lane",
                    "Field Lane, Chilton, WI 53014, United States",
                    "WI",
                    "venue",
                ),
                "street or trail",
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
            (
                "florham the field",
                _place(
                    "Florham Park",
                    "Austin",
                    "TX",
                    "Florham Park",
                    "Florham Park, Austin, TX 78731, United States",
                    "TX",
                    "venue",
                ),
                None,
            ),
            (
                "woodland charleston",
                _place(
                    "Woodland High School",
                    "Charleston",
                    "SC",
                    "Woodland High School",
                    "Woodland High School, Charleston, SC 29407, United States",
                    "SC",
                    "venue",
                ),
                None,
            ),
            (
                "wsfs the plex",
                _place(
                    "WSFS Bank SportsPlex",
                    "Somers Point",
                    "NJ",
                    "WSFS Bank SportsPlex",
                    "WSFS Bank SportsPlex, Somers Point, NJ 08244, United States",
                    "NJ",
                    "venue",
                ),
                None,
            ),
            (
                "zion west the field",
                _place(
                    "Zion's Bank Indoor West",
                    "Herriman",
                    "UT",
                    "Zion's Bank Indoor West",
                    "Zion's Bank Indoor West, Herriman, UT 84096, United States",
                    "UT",
                    "venue",
                ),
                None,
            ),
            (
                "voigt the park",
                _place(
                    "Voigt Soccer Park",
                    "Brookfield",
                    "WI",
                    "Voigt Soccer Park",
                    "Voigt Soccer Park, Brookfield, WI 53045, United States",
                    "WI",
                    "venue",
                ),
                None,
            ),
        ]
        for label, row, expected in cases:
            with self.subTest(label):
                self.assertEqual(script._place_skip_reason(row), expected)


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
                        geocode_kind="manual",
                        pin_rule="manual",
                        fetched_at=kick,
                    ),
                ]
            )
            session.commit()
        self.snapshot = Path(os.environ.get("TMPDIR", "/tmp")) / "mls-unpinned-complex-soccer-test.json"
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

    def test_dry_run_prints_the_top_hit_and_writes_no_pin(self) -> None:
        calls: list[tuple[str, str, str]] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append((name, city, state))
            return _hit(name + " Soccer")

        with Session(self.engine) as session:
            before = self._games(session)
            listed = unpinned_mls_complexes(session)
        self.assertEqual([row.name for row in listed], ["Probe Open Park"])
        self.assertEqual(listed[0].game_count, 2)
        self.assertEqual(listed[0].city, "Tampa")
        self.assertEqual(listed[0].state, "FL")

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(calls, [("Probe Open Park", "Tampa", "FL")])
        printed = "".join(lines)
        self.assertIn("Probe Open Park\tTampa\tFL\t2\tProbe Open Park Soccer\t100 Kickoff Way, Tampa, FL 33601, United States\t27.950600\t-82.457200", printed)
        self.assertIn("Dry run. No pins written.", printed)
        self.assertNotIn(FAKE_KEY, printed)
        payload = json.loads(self.snapshot.read_text())
        self.assertTrue(payload["complete"])
        self.assertEqual(payload["provider"], "geoapify")
        self.assertEqual(payload["counts"], {"candidates": 1, "hits": 1, "skipped": 0, "misses": 0})
        row = payload["complexes"][0]
        self.assertEqual(row["hit_state"], "FL")
        self.assertFalse(row["skipped"])
        self.assertEqual(row["query"], "Probe Open Park, Tampa, FL, soccer")
        self.assertEqual(row["top_hit_name"], "Probe Open Park Soccer")
        self.assertEqual(row["formatted_address"], "100 Kickoff Way, Tampa, FL 33601, United States")
        self.assertEqual(row["latitude"], 27.9506)
        self.assertEqual(row["longitude"], -82.4572)
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text())
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            self.assertIsNone(session.get(VenueFieldPoint, listed[0].venue_key))
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            assert miss is not None and manual is not None
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)
            self.assertEqual(manual.pin_rule, "manual")
            self.assertEqual(manual.latitude, 30.1)

    def test_lookup_failure_retries_then_writes_a_partial_snapshot(self) -> None:
        calls: list[str] = []
        delays: list[float] = []

        def explode(name: str, city: str, state: str):
            calls.append(name)
            raise PlacesUnavailable()

        def record_sleep(seconds: float) -> None:
            delays.append(seconds)

        backoff = script._LOOKUP_BACKOFF_SECONDS
        self.assertGreaterEqual(len(backoff), 2)
        self.assertTrue(all(later > earlier for earlier, later in zip(backoff, backoff[1:])))
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=explode),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", side_effect=record_sleep),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 1)
        self.assertEqual(calls, ["Probe Open Park"] * (len(backoff) + 1))
        self.assertEqual(delays, list(backoff))
        printed = "".join(lines)
        self.assertIn("Geoapify lookup unavailable for Probe Open Park, Tampa, FL.", printed)
        self.assertIn("Recorded as skipped.", printed)
        self.assertIn("Wrote a partial snapshot of 1 complex. No pins were written.", printed)
        self.assertIn("The next run continues after Probe Open Park.", printed)
        self.assertIn("lookup unavailable", printed)
        self.assertIn(f"Resume with: {script.RESUME_COMMAND}", printed)
        self.assertNotIn("--apply", printed)
        self.assertNotIn("No snapshot was written.", printed)
        self.assertNotIn("The next run starts at the first complex.", printed)
        payload = json.loads(self.snapshot.read_text())
        self.assertFalse(payload["complete"])
        self.assertEqual([row["name"] for row in payload["complexes"]], ["Probe Open Park"])
        skipped = payload["complexes"][0]
        self.assertTrue(skipped["skipped"])
        self.assertEqual(skipped["skip_reason"], "lookup unavailable")
        self.assertIsNone(skipped["latitude"])
        self.assertIsNone(skipped["longitude"])
        self.assertEqual(skipped["hit_state"], "")
        self.assertEqual(payload["counts"], {"candidates": 1, "hits": 0, "skipped": 1, "misses": 0})
        self.assertIn("continues after Probe Open Park", payload["note"])
        self.assertIn(script.RESUME_COMMAND, payload["note"])
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text())
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        with Session(self.engine) as session:
            self.assertEqual(session.scalar(select(VenueFieldPoint.venue_key).where(VenueFieldPoint.venue_name == "Probe Open Park")), None)

    def test_a_failed_lookup_succeeds_on_a_later_attempt(self) -> None:
        calls = 0
        delays: list[float] = []

        def flaky(name: str, city: str, state: str) -> SoccerComplexHit:
            nonlocal calls
            calls += 1
            if calls < 3:
                raise PlacesUnavailable()
            return _hit()

        def record_sleep(seconds: float) -> None:
            delays.append(seconds)

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=flaky),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", side_effect=record_sleep),
        ):
            with Session(self.engine) as session:
                code = script.dry_run(session, sleep=0, snapshot_path=self.snapshot)
        self.assertEqual(code, 0)
        self.assertEqual(calls, 3)
        self.assertEqual(delays, list(script._LOOKUP_BACKOFF_SECONDS[:2]))
        payload = json.loads(self.snapshot.read_text())
        self.assertTrue(payload["complete"])
        self.assertEqual(payload["complexes"][0]["latitude"], 27.9506)
        self.assertFalse(payload["complexes"][0]["skipped"])
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_apply_saves_a_manual_pin_and_leaves_games_alone(self) -> None:
        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            return _hit()

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                before = self._games(session)
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")), patch(
            "app.places._get", side_effect=AssertionError("geocode")
        ):
            with Session(self.engine) as session:
                code = script.apply_snapshot(session, self.snapshot)
        self.assertEqual(code, 0)
        key = make_venue_key("Probe Open Park", "Tampa", "FL")
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            pin = session.get(VenueFieldPoint, key)
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            assert pin is not None
            self.assertEqual(pin.pin_rule, "manual")
            self.assertEqual(pin.geocode_kind, "manual")
            self.assertEqual(pin.status, "found")
            self.assertIsNone(pin.provider)
            self.assertIsNone(pin.place_id)
            self.assertIsNone(pin.formatted_address)
            self.assertEqual(pin.latitude, 27.9506)
            self.assertEqual(pin.longitude, -82.4572)
            self.assertEqual(pin.venue_name, "Probe Open Park")
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 6)
            self.assertEqual(ecnl.away_score, 1)
            self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")
            manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
            assert manual is not None and miss is not None
            self.assertEqual(manual.latitude, 30.1)
            self.assertEqual(miss.status, "miss")
            self.assertIsNone(miss.latitude)

    def test_apply_skips_a_pin_added_after_the_dry_run(self) -> None:
        payload = {
            "complete": True,
            "complexes": [
                {
                    "venue_key": make_venue_key("Probe Open Park", "Tampa", "FL"),
                    "name": "Probe Open Park",
                    "city": "Tampa",
                    "state": "FL",
                    "game_count": 2,
                    "latitude": 27.9506,
                    "longitude": -82.4572,
                    "hit_state": "FL",
                    "skipped": False,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with Session(self.engine) as session:
            session.add(
                VenueFieldPoint(
                    venue_key=make_venue_key("Probe Open Park", "Tampa", "FL"),
                    venue_name="Probe Open Park",
                    city="Tampa",
                    state="FL",
                    status="miss",
                    pin_rule="miss",
                    fetched_at=datetime(2026, 9, 2, tzinfo=UTC),
                )
            )
            session.commit()
            before = self._games(session)
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                code = script.apply_snapshot(session, self.snapshot)
        self.assertEqual(code, 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            assert pin is not None
            self.assertEqual(pin.status, "miss")
            self.assertEqual(pin.pin_rule, "miss")
            self.assertIsNone(pin.latitude)

    def test_a_different_state_is_skipped_and_not_saved(self) -> None:
        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            return _hit(state="Georgia")

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        printed = "".join(lines)
        self.assertIn("skipped", printed)
        self.assertIn("Georgia", printed)
        payload = json.loads(self.snapshot.read_text())
        row = payload["complexes"][0]
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "Georgia")
        self.assertIsNone(row["latitude"])
        self.assertIsNone(row["longitude"])
        self.assertEqual(payload["counts"], {"candidates": 1, "hits": 0, "skipped": 1, "misses": 0})
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_a_full_state_name_matches_and_is_saved(self) -> None:
        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            return _hit(state="Florida")

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        payload = json.loads(self.snapshot.read_text())
        row = payload["complexes"][0]
        self.assertFalse(row["skipped"])
        self.assertEqual(row["hit_state"], "Florida")
        self.assertEqual(row["latitude"], 27.9506)
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            assert pin is not None
            self.assertEqual(pin.pin_rule, "manual")
            self.assertEqual(pin.latitude, 27.9506)

    def test_a_hit_with_no_state_is_skipped(self) -> None:
        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            return _hit(state="")

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertIn("skipped", "".join(lines))
        row = json.loads(self.snapshot.read_text())["complexes"][0]
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "")
        self.assertIsNone(row["latitude"])
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_apply_never_writes_a_skipped_hit(self) -> None:
        payload = {
            "complete": True,
            "complexes": [
                {
                    "venue_key": make_venue_key("Probe Open Park", "Tampa", "FL"),
                    "name": "Probe Open Park",
                    "city": "Tampa",
                    "state": "FL",
                    "game_count": 2,
                    "latitude": 27.9506,
                    "longitude": -82.4572,
                    "hit_state": "GA",
                    "skipped": True,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with Session(self.engine) as session:
            before = self._games(session)
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_apply_rejects_a_mismatched_state_without_the_flag(self) -> None:
        payload = {
            "complete": True,
            "complexes": [
                {
                    "venue_key": make_venue_key("Probe Open Park", "Tampa", "FL"),
                    "name": "Probe Open Park",
                    "city": "Tampa",
                    "state": "FL",
                    "game_count": 2,
                    "latitude": 27.9506,
                    "longitude": -82.4572,
                    "hit_state": "GA",
                    "skipped": False,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_a_miss_hit_is_not_stored_as_a_pin(self) -> None:
        def fake(name: str, city: str, state: str):
            return None

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        payload = json.loads(self.snapshot.read_text())
        self.assertIsNone(payload["complexes"][0]["latitude"])
        self.assertEqual(payload["counts"]["misses"], 1)
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_incomplete_snapshot_writes_nothing(self) -> None:
        self.snapshot.write_text(json.dumps({"complete": False, "complexes": []}), encoding="utf-8")
        with Session(self.engine) as session:
            before = self._games(session)
            with self.assertRaises(SystemExit):
                script.apply_snapshot(session, self.snapshot)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_apply_does_not_save_a_partial_snapshot(self) -> None:
        payload = {
            "complete": False,
            "complexes": [
                {
                    "venue_key": make_venue_key("Probe Open Park", "Tampa", "FL"),
                    "name": "Probe Open Park",
                    "city": "Tampa",
                    "state": "FL",
                    "game_count": 2,
                    "latitude": 27.9506,
                    "longitude": -82.4572,
                    "hit_state": "FL",
                    "skipped": False,
                }
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with Session(self.engine) as session:
            before = self._games(session)
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))

    def test_a_later_run_continues_after_the_last_completed_complex(self) -> None:
        self._add_mls_complex("Alpha Park")
        self._add_mls_complex("Bravo Park")
        self._add_mls_complex("Charlie Park")
        calls: list[str] = []
        delays: list[float] = []
        fail = {"charlie": True}

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append(name)
            if name == "Charlie Park" and fail["charlie"]:
                raise PlacesUnavailable()
            if name == "Bravo Park":
                return _hit(name + " Soccer", state="Georgia")
            return _hit(name + " Soccer", state="FL")

        def record_sleep(seconds: float) -> None:
            delays.append(seconds)

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", side_effect=record_sleep),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        printed = "".join(lines)
        self.assertEqual(
            calls,
            ["Alpha Park", "Bravo Park", "Charlie Park", "Charlie Park", "Charlie Park", "Charlie Park"],
        )
        self.assertEqual(delays, [0.0, 0.0, *script._LOOKUP_BACKOFF_SECONDS])
        self.assertIn("The next run continues after Charlie Park.", printed)
        self.assertIn("lookup unavailable", printed)
        self.assertIn(f"Resume with: {script.RESUME_COMMAND}", printed)
        self.assertNotIn("--apply", printed)
        self.assertNotIn("No snapshot was written.", printed)
        partial = json.loads(self.snapshot.read_text())
        self.assertFalse(partial["complete"])
        self.assertEqual([row["name"] for row in partial["complexes"]], ["Alpha Park", "Bravo Park", "Charlie Park"])
        self.assertFalse(partial["complexes"][0]["skipped"])
        self.assertEqual(partial["complexes"][0]["latitude"], 27.9506)
        self.assertTrue(partial["complexes"][1]["skipped"])
        self.assertEqual(partial["complexes"][1]["hit_state"], "Georgia")
        self.assertIsNone(partial["complexes"][1]["latitude"])
        charlie = partial["complexes"][2]
        self.assertTrue(charlie["skipped"])
        self.assertEqual(charlie["skip_reason"], "lookup unavailable")
        self.assertEqual(charlie["hit_state"], "")
        self.assertIsNone(charlie["latitude"])
        self.assertIsNone(charlie["longitude"])
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit):
                    script.apply_snapshot(session, self.snapshot)
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Alpha Park", "Tampa", "FL")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Bravo Park", "Tampa", "FL")))

        self._add_mls_complex("Aardvark Park")
        self._add_mls_complex("Buck Park")
        fail["charlie"] = False
        calls.clear()
        delays.clear()
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", side_effect=record_sleep),
            patch("sys.stdout") as stdout,
        ):
            lines = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                before = self._games(session)
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        resumed = "".join(lines)
        self.assertEqual(calls, ["Probe Open Park"])
        self.assertNotIn("Aardvark", resumed)
        self.assertNotIn("Buck Park", resumed)
        self.assertNotIn("retry\tCharlie Park", resumed)
        self.assertIn("resuming after Charlie Park completed=3 remaining=1", resumed)
        self.assertNotIn("--apply", resumed)
        finished = json.loads(self.snapshot.read_text())
        self.assertTrue(finished["complete"])
        self.assertEqual(
            [row["name"] for row in finished["complexes"]],
            ["Alpha Park", "Bravo Park", "Charlie Park", "Probe Open Park"],
        )
        bravo = finished["complexes"][1]
        self.assertTrue(bravo["skipped"])
        self.assertEqual(bravo["hit_state"], "Georgia")
        self.assertIsNone(bravo["latitude"])
        charlie = finished["complexes"][2]
        self.assertTrue(charlie["skipped"])
        self.assertEqual(charlie["skip_reason"], "lookup unavailable")
        self.assertIsNone(charlie["latitude"])
        self.assertIsNone(charlie["longitude"])
        self.assertEqual(finished["counts"], {"candidates": 4, "hits": 2, "skipped": 2, "misses": 0})
        self.assertNotIn("Aardvark Park", [row["name"] for row in finished["complexes"]])
        self.assertNotIn("Buck Park", [row["name"] for row in finished["complexes"]])
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            alpha = session.get(VenueFieldPoint, make_venue_key("Alpha Park", "Tampa", "FL"))
            bravo_pin = session.get(VenueFieldPoint, make_venue_key("Bravo Park", "Tampa", "FL"))
            charlie_pin = session.get(VenueFieldPoint, make_venue_key("Charlie Park", "Tampa", "FL"))
            probe = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            assert alpha is not None and probe is not None
            self.assertEqual(alpha.pin_rule, "manual")
            self.assertEqual(alpha.latitude, 27.9506)
            self.assertIsNone(bravo_pin)
            self.assertIsNone(charlie_pin)
            self.assertEqual(probe.pin_rule, "manual")
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Aardvark Park", "Tampa", "FL")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Buck Park", "Tampa", "FL")))
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 6)
            self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")

    def test_resume_skips_ahead_when_the_last_complex_was_pinned(self) -> None:
        self._add_mls_complex("Alpha Park")
        self._add_mls_complex("Bravo Park")
        self._add_mls_complex("Charlie Park")
        fail = {"charlie": True}
        calls: list[str] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append(name)
            if name == "Charlie Park" and fail["charlie"]:
                raise PlacesUnavailable()
            if name == "Bravo Park":
                return _hit(name + " Soccer", state="Georgia")
            return _hit(name + " Soccer", state="FL")

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", return_value=None),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        partial = json.loads(self.snapshot.read_text())
        charlie = partial["complexes"][2]
        self.assertEqual(charlie["skip_reason"], "lookup unavailable")
        self.assertIsNone(charlie["latitude"])
        with Session(self.engine) as session:
            session.add(
                VenueFieldPoint(
                    venue_key=charlie["venue_key"],
                    venue_name="Charlie Park",
                    city="Tampa",
                    state="FL",
                    status="miss",
                    pin_rule="miss",
                    fetched_at=datetime(2026, 9, 2, tzinfo=UTC),
                )
            )
            session.commit()
        fail["charlie"] = False
        calls.clear()
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", return_value=None),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(calls, ["Probe Open Park"])
        finished = json.loads(self.snapshot.read_text())
        self.assertTrue(finished["complete"])
        self.assertEqual(
            [row["name"] for row in finished["complexes"]],
            ["Alpha Park", "Bravo Park", "Charlie Park", "Probe Open Park"],
        )
        self.assertTrue(finished["complexes"][1]["skipped"])
        self.assertEqual(finished["complexes"][1]["hit_state"], "Georgia")
        self.assertIsNone(finished["complexes"][1]["latitude"])
        self.assertTrue(finished["complexes"][2]["skipped"])
        self.assertEqual(finished["complexes"][2]["skip_reason"], "lookup unavailable")
        self.assertIsNone(finished["complexes"][2]["latitude"])
        with Session(self.engine) as session:
            pinned = session.get(VenueFieldPoint, charlie["venue_key"])
            assert pinned is not None
            self.assertEqual(pinned.status, "miss")
            self.assertEqual(pinned.pin_rule, "miss")
            self.assertIsNone(pinned.latitude)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Alpha Park", "Tampa", "FL")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Bravo Park", "Tampa", "FL")))

    def test_a_finished_snapshot_is_not_a_resume_point(self) -> None:
        calls: list[str] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append(name)
            return _hit()

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
            self.assertEqual(calls, ["Probe Open Park"])
            calls.clear()
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(calls, ["Probe Open Park"])
        payload = json.loads(self.snapshot.read_text())
        self.assertTrue(payload["complete"])
        self.assertEqual([row["name"] for row in payload["complexes"]], ["Probe Open Park"])

    def test_exhausted_lookup_is_skipped_and_the_next_run_continues(self) -> None:
        self._add_mls_complex("Alpha Park")
        self._add_mls_complex("Gainesville High School - AUX", city="Northern Virginia", state="VA")
        self._add_mls_complex("Hotel Park")
        calls: list[str] = []
        delays: list[float] = []

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            calls.append(name)
            if name == "Gainesville High School - AUX":
                raise PlacesUnavailable()
            if name == "Alpha Park":
                return _hit(name + " Soccer", state="Georgia")
            return _hit(name + " Soccer", state="FL")

        def record_sleep(seconds: float) -> None:
            delays.append(seconds)

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", side_effect=record_sleep),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 1)
        self.assertEqual(
            calls,
            ["Alpha Park", *["Gainesville High School - AUX"] * (len(script._LOOKUP_BACKOFF_SECONDS) + 1)],
        )
        self.assertEqual(delays, [0.0, *script._LOOKUP_BACKOFF_SECONDS])
        printed = "".join(lines)
        self.assertIn(
            "skipped\tGainesville High School - AUX\tNorthern Virginia\tVA\t1\t\t\t\tlookup unavailable",
            printed,
        )
        self.assertIn(
            "Geoapify lookup unavailable for Gainesville High School - AUX, Northern Virginia, VA.",
            printed,
        )
        self.assertIn("The next run continues after Gainesville High School - AUX.", printed)
        self.assertIn(f"Resume with: {script.RESUME_COMMAND}", printed)
        self.assertNotIn("--apply", printed)
        partial = json.loads(self.snapshot.read_text())
        self.assertFalse(partial["complete"])
        self.assertEqual([row["name"] for row in partial["complexes"]], ["Alpha Park", "Gainesville High School - AUX"])
        alpha = partial["complexes"][0]
        self.assertTrue(alpha["skipped"])
        self.assertEqual(alpha["hit_state"], "Georgia")
        self.assertIsNone(alpha["latitude"])
        self.assertNotIn("skip_reason", alpha)
        gainesville = partial["complexes"][1]
        self.assertTrue(gainesville["skipped"])
        self.assertEqual(gainesville["skip_reason"], "lookup unavailable")
        self.assertEqual(gainesville["hit_state"], "")
        self.assertIsNone(gainesville["latitude"])
        self.assertIsNone(gainesville["longitude"])
        self.assertIn("continues after Gainesville High School - AUX", partial["note"])
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.apply_snapshot(session, self.snapshot)
        self.assertIn("partial snapshot is not applied", str(caught.exception))
        gainesville_key = make_venue_key("Gainesville High School - AUX", "Northern Virginia", "VA")
        with Session(self.engine) as session:
            self.assertIsNone(session.get(VenueFieldPoint, gainesville_key))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Alpha Park", "Tampa", "FL")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Hotel Park", "Tampa", "FL")))

        calls.clear()
        delays.clear()
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch.object(script.time, "sleep", side_effect=record_sleep),
            patch("sys.stdout") as stdout,
        ):
            lines = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                before = self._games(session)
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        resumed = "".join(lines)
        self.assertEqual(calls, ["Hotel Park", "Probe Open Park"])
        self.assertNotIn("retry\tGainesville High School - AUX", resumed)
        self.assertIn(
            "resuming after Gainesville High School - AUX completed=2 remaining=2",
            resumed,
        )
        self.assertEqual(delays, [0.0])
        finished = json.loads(self.snapshot.read_text())
        self.assertTrue(finished["complete"])
        self.assertEqual(
            [row["name"] for row in finished["complexes"]],
            ["Alpha Park", "Gainesville High School - AUX", "Hotel Park", "Probe Open Park"],
        )
        self.assertEqual(finished["complexes"][0]["hit_state"], "Georgia")
        self.assertTrue(finished["complexes"][0]["skipped"])
        self.assertIsNone(finished["complexes"][0]["latitude"])
        skipped_lookup = finished["complexes"][1]
        self.assertTrue(skipped_lookup["skipped"])
        self.assertEqual(skipped_lookup["skip_reason"], "lookup unavailable")
        self.assertIsNone(skipped_lookup["latitude"])
        self.assertIsNone(skipped_lookup["longitude"])
        self.assertEqual(finished["complexes"][2]["latitude"], 27.9506)
        self.assertFalse(finished["complexes"][2]["skipped"])
        self.assertEqual(finished["counts"], {"candidates": 4, "hits": 2, "skipped": 2, "misses": 0})
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            self.assertIsNone(session.get(VenueFieldPoint, gainesville_key))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Alpha Park", "Tampa", "FL")))
            hotel = session.get(VenueFieldPoint, make_venue_key("Hotel Park", "Tampa", "FL"))
            probe = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            assert hotel is not None and probe is not None
            self.assertEqual(hotel.pin_rule, "manual")
            self.assertEqual(hotel.latitude, 27.9506)
            self.assertEqual(probe.pin_rule, "manual")
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 6)

    def test_dry_run_skips_a_street_and_a_different_city(self) -> None:
        self._add_mls_complex("Florham Park", "Austin", "TX")
        self._add_mls_complex("Woodland High School", "Charleston", "SC")

        def fake(name: str, city: str, state: str) -> SoccerComplexHit:
            if name == "Florham Park":
                return SoccerComplexHit(
                    name="Florham Park Drive",
                    formatted_address="Florham Park Drive, Austin, TX 78731, United States",
                    latitude=30.35,
                    longitude=-97.75,
                    place_id=None,
                    kind="venue",
                    state="TX",
                    city="Austin",
                )
            if name == "Woodland High School":
                return SoccerComplexHit(
                    name="Woodland High School",
                    formatted_address="Woodland High School, Pregnall, SC 29445, United States",
                    latitude=33.15,
                    longitude=-80.18,
                    place_id=None,
                    kind="venue",
                    state="SC",
                    city="Pregnall",
                )
            return _hit(name + " Soccer")

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                before = self._games(session)
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        payload = json.loads(self.snapshot.read_text())
        by_name = {row["name"]: row for row in payload["complexes"]}
        florham = by_name["Florham Park"]
        self.assertTrue(florham["skipped"])
        self.assertEqual(florham["skip_reason"], "street or trail")
        self.assertEqual(florham["top_hit_name"], "Florham Park Drive")
        self.assertEqual(florham["hit_state"], "TX")
        self.assertIsNone(florham["latitude"])
        self.assertIsNone(florham["longitude"])
        self.assertTrue(names_match("Florham Park", florham["top_hit_name"]))
        woodland = by_name["Woodland High School"]
        self.assertTrue(woodland["skipped"])
        self.assertEqual(woodland["skip_reason"], "different city")
        self.assertEqual(woodland["top_hit_name"], "Woodland High School")
        self.assertEqual(woodland["hit_state"], "SC")
        self.assertIsNone(woodland["latitude"])
        self.assertTrue(names_match(woodland["name"], woodland["top_hit_name"]))
        probe = by_name["Probe Open Park"]
        self.assertFalse(probe["skipped"])
        self.assertEqual(probe["latitude"], 27.9506)
        self.assertEqual(payload["counts"], {"candidates": 3, "hits": 1, "skipped": 2, "misses": 0})
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            pin = session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL"))
            assert pin is not None
            self.assertEqual(pin.pin_rule, "manual")
            self.assertEqual(pin.latitude, 27.9506)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Florham Park", "Austin", "TX")))
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Woodland High School", "Charleston", "SC")))
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 6)
            self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")

    def test_apply_drops_in_state_places_that_are_not_the_field(self) -> None:
        kept = [
            (
                "Brookfield Soccer Complex",
                "Brookfield",
                "WI",
                "Brookfield Soccer Complex",
                "Brookfield Soccer Complex, 1000 Soccer Park Dr, Brookfield, WI 53045, United States",
                "WI",
                "venue",
                43.060567,
                -88.106479,
            ),
            (
                "Probe Open Park",
                "Tampa",
                "FL",
                "Probe Open Park",
                "Probe Open Park, Tampa, FL 33601, United States",
                "FL",
                "venue",
                27.9506,
                -82.4572,
            ),
        ]
        dropped = [
            (
                "Voigt Soccer Park SunAnt",
                "Brookfield",
                "WI",
                "Soccer Park Trail",
                "Soccer Park Trail, Union Grove, WI 53182, United States",
                "WI",
                "venue",
                42.66,
                -88.05,
            ),
            (
                "WSFS Bank SportsPlex",
                "Somers Point",
                "NJ",
                "Somers Point",
                "Somers Point, NJ 08244, United States",
                "NJ",
                "city",
                39.3176,
                -74.5946,
            ),
            (
                "Zion's Bank Indoor East",
                "North Salt Lake",
                "UT",
                "Eastpointe Circle",
                "Eastpointe Circle, North Salt Lake, UT 84054, United States",
                "UT",
                "venue",
                40.848,
                -111.907,
            ),
            (
                "Zion's Bank Indoor West",
                "Herriman",
                "UT",
                "West 2600 West",
                "West 2600 West, Herriman, UT 84096, United States",
                "UT",
                "venue",
                40.514,
                -112.033,
            ),
            (
                "Zion's Bank Indoor West",
                "North Salt Lake",
                "UT",
                "North Salt Lake City Center",
                "North Salt Lake City Center, North Salt Lake, UT 84054, United States",
                "UT",
                "venue",
                40.843,
                -111.907,
            ),
            (
                "Woodland High School",
                "Charleston",
                "SC",
                "Woodland High School",
                "Woodland High School, Pregnall, SC 29445, United States",
                "SC",
                "venue",
                33.15,
                -80.18,
            ),
            (
                "Episcopal",
                "Alexandria",
                "VA",
                "Lancaster County Trail",
                "Lancaster County Trail, Lancaster, VA 22503, United States",
                "VA",
                "venue",
                37.77,
                -76.47,
            ),
            (
                "Falzone",
                "Manitowoc",
                "WI",
                "Field Lane",
                "Field Lane, Chilton, WI 53014, United States",
                "WI",
                "venue",
                44.03,
                -88.16,
            ),
            (
                "Florham Park",
                "Austin",
                "TX",
                "Florham Park Drive",
                "Florham Park Drive, Austin, TX 78731, United States",
                "TX",
                "venue",
                30.35,
                -97.75,
            ),
            (
                "Coastal Park",
                "Tampa",
                "FL",
                "Coastal Park",
                "Coastal Park, Tampa, FL 33601, United States",
                "GA",
                "venue",
                33.75,
                -84.39,
            ),
        ]
        for name, city, state, *_rest in (*kept, *dropped):
            if (name, city, state) == ("Probe Open Park", "Tampa", "FL"):
                continue
            self._add_mls_complex(name, city, state)
        self._add_mls_complex("Quiet Park", "Tampa", "FL")
        with Session(self.engine) as session:
            before = self._games(session)
            keys = {(row.name, row.city, row.state): row.venue_key for row in unpinned_mls_complexes(session)}
        rows = []
        for name, city, state, hit_name, address, hit_state, kind, latitude, longitude in (*kept, *dropped):
            rows.append(
                {
                    "venue_key": keys[(name, city, state)],
                    "name": name,
                    "city": city,
                    "state": state,
                    "game_count": 2 if name == "Probe Open Park" else 1,
                    "top_hit_name": hit_name,
                    "formatted_address": address,
                    "hit_state": hit_state,
                    "geocode_kind": kind,
                    "latitude": latitude,
                    "longitude": longitude,
                    "skipped": False,
                }
            )
        quiet_key = keys[("Quiet Park", "Tampa", "FL")]
        rows.append(
            {
                "venue_key": quiet_key,
                "name": "Quiet Park",
                "city": "Tampa",
                "state": "FL",
                "game_count": 1,
                "top_hit_name": "",
                "formatted_address": "",
                "hit_state": "",
                "geocode_kind": None,
                "latitude": None,
                "longitude": None,
                "skipped": False,
            }
        )
        coastal = next(row for row in rows if row["name"] == "Coastal Park")
        self.assertIsNone(script._place_skip_reason(coastal))
        self.assertFalse(states_match(coastal["state"], coastal["hit_state"]))
        florham = next(row for row in rows if row["name"] == "Florham Park")
        self.assertEqual(script._place_skip_reason(florham), "street or trail")
        self.assertTrue(names_match(florham["name"], florham["top_hit_name"]))
        self.snapshot.write_text(json.dumps({"complete": True, "complexes": rows}), encoding="utf-8")
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
        ):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            for name, city, state, _hit_name, _address, _hit_state, _kind, latitude, longitude in kept:
                pin = session.get(VenueFieldPoint, keys[(name, city, state)])
                assert pin is not None
                self.assertEqual(pin.pin_rule, "manual")
                self.assertEqual(pin.geocode_kind, "manual")
                self.assertEqual(pin.status, "found")
                self.assertEqual(pin.latitude, latitude)
                self.assertEqual(pin.longitude, longitude)
                self.assertEqual(pin.venue_name, name)
            for name, city, state, *_rest in dropped:
                self.assertIsNone(session.get(VenueFieldPoint, keys[(name, city, state)]))
            self.assertIsNone(session.get(VenueFieldPoint, quiet_key))
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.city, "Tampa")
            self.assertEqual(ecnl.state, "FL")
            self.assertEqual(ecnl.field_name, "Keep Me")
            self.assertEqual(ecnl.home_score, 6)
            self.assertEqual(ecnl.away_score, 1)
            self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")

    def _manual_pin(
        self,
        name: str,
        city: str,
        state: str,
        latitude: float,
        longitude: float,
        **overrides: object,
    ) -> VenueFieldPoint:
        pin = VenueFieldPoint(
            venue_key=make_venue_key(name, city, state),
            venue_name=name,
            city=city,
            state=state,
            status="found",
            latitude=latitude,
            longitude=longitude,
            geocode_kind="manual",
            pin_rule="manual",
            fetched_at=datetime(2026, 9, 2, tzinfo=UTC),
        )
        for field, value in overrides.items():
            setattr(pin, field, value)
        return pin

    def _hit_at(
        self,
        name: str,
        address: str,
        latitude: float,
        longitude: float,
        state: str,
        *,
        kind: str = "venue",
        city: str = "",
    ) -> SoccerComplexHit:
        return SoccerComplexHit(
            name=name,
            formatted_address=address,
            latitude=latitude,
            longitude=longitude,
            place_id=None,
            kind=kind,
            state=state,
            city=city,
        )

    def test_drop_failed_uses_the_saved_pins_and_not_a_snapshot(self) -> None:
        remove = [
            (
                "Voigt Soccer Park SunAnt",
                "Brookfield",
                "WI",
                42.66,
                -88.05,
                self._hit_at(
                    "Soccer Park Trail",
                    "Soccer Park Trail, Union Grove, WI 53182, United States",
                    42.66,
                    -88.05,
                    "WI",
                    kind="place",
                    city="Union Grove",
                ),
                "street or trail",
            ),
            (
                "WSFS Bank SportsPlex",
                "Somers Point",
                "NJ",
                39.3176,
                -74.5946,
                self._hit_at(
                    "Somers Point",
                    "Somers Point, NJ 08244, United States",
                    39.3176,
                    -74.5946,
                    "NJ",
                    kind="city",
                    city="Somers Point",
                ),
                "town or city center",
            ),
            (
                "Zion's Bank Indoor East",
                "North Salt Lake",
                "UT",
                40.848,
                -111.907,
                self._hit_at(
                    "Eastpointe Circle",
                    "Eastpointe Circle, North Salt Lake, UT 84054, United States",
                    40.848,
                    -111.907,
                    "UT",
                    city="North Salt Lake",
                ),
                "street or trail",
            ),
            (
                "Zion's Bank Indoor West",
                "Herriman",
                "UT",
                40.514,
                -112.033,
                self._hit_at(
                    "West 2600 West",
                    "West 2600 West, Herriman, UT 84096, United States",
                    40.514,
                    -112.033,
                    "UT",
                    city="Herriman",
                ),
                "street or trail",
            ),
            (
                "Zion's Bank Indoor West",
                "North Salt Lake",
                "UT",
                40.843,
                -111.907,
                self._hit_at(
                    "North Salt Lake City Center",
                    "North Salt Lake City Center, North Salt Lake, UT 84054, United States",
                    40.843,
                    -111.907,
                    "UT",
                    city="North Salt Lake",
                ),
                "town or city center",
            ),
            (
                "Woodland High School",
                "Charleston",
                "SC",
                33.15,
                -80.18,
                self._hit_at(
                    "Woodland High School",
                    "Woodland High School, Pregnall, SC 29445, United States",
                    33.15,
                    -80.18,
                    "SC",
                    city="Pregnall",
                ),
                "different city",
            ),
        ]
        keep = [
            (
                "Brookfield Soccer Complex",
                "Brookfield",
                "WI",
                43.060567,
                -88.106479,
                self._hit_at(
                    "Brookfield Soccer Complex",
                    "Brookfield Soccer Complex, 1000 Soccer Park Dr, Brookfield, WI 53045, United States",
                    43.060567,
                    -88.106479,
                    "WI",
                    city="Brookfield",
                ),
            ),
            (
                "Voigt Soccer Park",
                "Brookfield",
                "WI",
                43.06,
                -88.12,
                self._hit_at(
                    "Voigt Soccer Park",
                    "Voigt Soccer Park, Brookfield, WI 53045, United States",
                    43.06,
                    -88.12,
                    "WI",
                    city="Brookfield",
                ),
            ),
            (
                "WSFS Bank SportsPlex Field",
                "Somers Point",
                "NJ",
                39.32,
                -74.6,
                self._hit_at(
                    "WSFS Bank SportsPlex Field",
                    "WSFS Bank SportsPlex Field, Somers Point, NJ 08244, United States",
                    39.32,
                    -74.6,
                    "NJ",
                    city="Somers Point",
                ),
            ),
            (
                "Zion's Bank Indoor West Field",
                "Herriman",
                "UT",
                40.51,
                -112.03,
                self._hit_at(
                    "Zion's Bank Indoor West Field",
                    "Zion's Bank Indoor West Field, Herriman, UT 84096, United States",
                    40.51,
                    -112.03,
                    "UT",
                    city="Herriman",
                ),
            ),
            (
                "Woodland High School Field",
                "Charleston",
                "SC",
                32.8,
                -79.95,
                self._hit_at(
                    "Woodland High School Field",
                    "Woodland High School Field, Charleston, SC 29407, United States",
                    32.8,
                    -79.95,
                    "SC",
                    city="Charleston",
                ),
            ),
        ]
        hits: dict[tuple[float, float], SoccerComplexHit] = {}
        for name, _city, _state, latitude, longitude, hit, _reason in remove:
            hits[(latitude, longitude)] = hit
            self._add_mls_complex(name, _city, _state)
        for name, city, state, latitude, longitude, hit in keep:
            hits[(latitude, longitude)] = hit
            self._add_mls_complex(name, city, state)
        self._add_mls_complex("Coastal Park", "Tampa", "FL")
        hits[(33.75, -84.39)] = self._hit_at(
            "Coastal Park Drive",
            "Coastal Park Drive, Atlanta, GA 30303, United States",
            33.75,
            -84.39,
            "GA",
            city="Atlanta",
        )
        self._add_mls_complex("Falzone", "Manitowoc", "WI")
        hits[(44.03, -88.16)] = self._hit_at(
            "Field Lane",
            "Field Lane, Chilton, WI 53014, United States",
            45.03,
            -88.16,
            "WI",
            city="Chilton",
        )
        self._add_mls_complex("Admin Meadow", "Tampa", "FL")
        self._add_mls_complex("Shared Blank", "Tampa", "FL")
        self._add_mls_complex("Shared Blank", "", "FL")
        hits[(30.1, -81.5)] = self._hit_at(
            "Probe Manual Park",
            "Probe Manual Park, Tampa, FL 33601, United States",
            30.1,
            -81.5,
            "FL",
            city="Tampa",
        )

        def fake(latitude: float, longitude: float) -> SoccerComplexHit:
            for (lat, lon), hit in hits.items():
                if abs(lat - latitude) < 1e-6 and abs(lon - longitude) < 1e-6:
                    return hit
            raise AssertionError(f"unexpected lookup {latitude}, {longitude}")

        with Session(self.engine) as session:
            for name, city, state, latitude, longitude, _hit, _reason in remove:
                session.add(self._manual_pin(name, city, state, latitude, longitude))
            for name, city, state, latitude, longitude, _hit in keep:
                session.add(self._manual_pin(name, city, state, latitude, longitude))
            session.add(self._manual_pin("Coastal Park", "Tampa", "FL", 33.75, -84.39))
            session.add(self._manual_pin("Falzone", "Manitowoc", "WI", 44.03, -88.16))
            session.add(self._manual_pin("Admin Meadow", "Tampa", "FL", 27.91, -82.41, pin_rule="admin"))
            session.add(self._manual_pin("Shared Blank", "Tampa", "FL", 27.2, -82.2))
            session.add(self._manual_pin("Blank Only", "", "FL", 27.3, -82.3))
            session.add(
                VenueFieldPoint(
                    venue_key=make_venue_key("Probe ECNL Only Park", "Tampa", "FL"),
                    venue_name="Probe ECNL Only Park",
                    city="Tampa",
                    state="FL",
                    status="found",
                    latitude=27.4,
                    longitude=-82.4,
                    geocode_kind="manual",
                    pin_rule="manual",
                    fetched_at=datetime(2026, 9, 2, tzinfo=UTC),
                )
            )
            session.commit()
            before = self._games(session)
        blank = self.snapshot.with_name("mls-blank-city-home-team.json")
        blank.write_text("{not json", encoding="utf-8")
        self.assertFalse(script.SNAPSHOT.exists())
        try:
            with (
                patch.object(script, "reverse_geocode_place", side_effect=fake),
                patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("dry run")),
                patch("app.places._get", side_effect=AssertionError("geocode")),
                patch("sys.stdout") as stdout,
            ):
                lines: list[str] = []
                stdout.write.side_effect = lambda text: lines.append(text)
                with Session(self.engine) as session:
                    self.assertEqual(script.drop_failed_pins(session, write=False, sleep=0), 0)
            preview = "".join(lines)
            self.assertIn("would remove\tVoigt Soccer Park SunAnt\tBrookfield\tWI\tstreet or trail", preview)
            self.assertNotIn("would remove\tVoigt Soccer Park\tBrookfield\tWI", preview)
            self.assertIn("would remove\tWSFS Bank SportsPlex\tSomers Point\tNJ\ttown or city center", preview)
            self.assertIn("would remove\tZion's Bank Indoor East\tNorth Salt Lake\tUT\tstreet or trail", preview)
            self.assertIn("would remove\tZion's Bank Indoor West\tHerriman\tUT\tstreet or trail", preview)
            self.assertIn("would remove\tZion's Bank Indoor West\tNorth Salt Lake\tUT\ttown or city center", preview)
            self.assertIn("would remove\tWoodland High School\tCharleston\tSC\tdifferent city", preview)
            self.assertNotIn("would remove\tBrookfield Soccer Complex", preview)
            self.assertNotIn("would remove\tWSFS Bank SportsPlex Field", preview)
            self.assertNotIn("would remove\tWoodland High School Field", preview)
            self.assertIn("skip\tShared Blank\tTampa\tFL\tblank city", preview)
            self.assertIn("skip\tCoastal Park\tTampa\tFL\tGA", preview)
            self.assertIn("skip\tFalzone\tManitowoc\tWI\tnot at the pin", preview)
            self.assertIn("skip\tAdmin Meadow\tTampa\tFL\tnot the manual pin", preview)
            self.assertIn("Dry run. No pins removed. Games were not changed.", preview)
            self.assertIn(script.DROP_COMMAND, preview)
            self.assertNotIn("mls-unpinned-complex-soccer.json", preview)
            self.assertNotIn(FAKE_KEY, preview)
            with Session(self.engine) as session:
                self.assertEqual(self._games(session), before)
                for name, city, state, *_rest in remove:
                    self.assertIsNotNone(session.get(VenueFieldPoint, make_venue_key(name, city, state)))
            with (
                patch.object(script, "reverse_geocode_place", side_effect=fake),
                patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("dry run")),
                patch("app.places._get", side_effect=AssertionError("geocode")),
            ):
                with Session(self.engine) as session:
                    self.assertEqual(script.drop_failed_pins(session, write=True, sleep=0), 0)
            self.assertFalse(script.SNAPSHOT.exists())
            self.assertEqual(blank.read_bytes(), b"{not json")
            with Session(self.engine) as session:
                self.assertEqual(self._games(session), before)
                for name, city, state, *_rest in remove:
                    self.assertIsNone(session.get(VenueFieldPoint, make_venue_key(name, city, state)))
                for name, city, state, latitude, longitude, _hit in keep:
                    pin = session.get(VenueFieldPoint, make_venue_key(name, city, state))
                    assert pin is not None
                    self.assertEqual(pin.latitude, latitude)
                    self.assertEqual(pin.longitude, longitude)
                coastal = session.get(VenueFieldPoint, make_venue_key("Coastal Park", "Tampa", "FL"))
                falzone = session.get(VenueFieldPoint, make_venue_key("Falzone", "Manitowoc", "WI"))
                admin = session.get(VenueFieldPoint, make_venue_key("Admin Meadow", "Tampa", "FL"))
                shared = session.get(VenueFieldPoint, make_venue_key("Shared Blank", "Tampa", "FL"))
                blank_only = session.get(VenueFieldPoint, make_venue_key("Blank Only", "", "FL"))
                manual = session.get(VenueFieldPoint, make_venue_key("Probe Manual Park", "Tampa", "FL"))
                miss = session.get(VenueFieldPoint, make_venue_key("Probe Miss Park", "Tampa", "FL"))
                ecnl_pin = session.get(VenueFieldPoint, make_venue_key("Probe ECNL Only Park", "Tampa", "FL"))
                assert coastal is not None and falzone is not None and admin is not None
                assert shared is not None and blank_only is not None and manual is not None
                assert miss is not None and ecnl_pin is not None
                self.assertEqual(coastal.latitude, 33.75)
                self.assertEqual(falzone.latitude, 44.03)
                self.assertEqual(admin.pin_rule, "admin")
                self.assertEqual(shared.latitude, 27.2)
                self.assertEqual(blank_only.latitude, 27.3)
                self.assertEqual(manual.latitude, 30.1)
                self.assertEqual(miss.status, "miss")
                self.assertEqual(ecnl_pin.latitude, 27.4)
                ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
                self.assertEqual(ecnl.city, "Tampa")
                self.assertEqual(ecnl.state, "FL")
                self.assertEqual(ecnl.field_name, "Keep Me")
                self.assertEqual(ecnl.home_score, 6)
                self.assertEqual(ecnl.away_score, 1)
                self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")
        finally:
            blank.unlink()

    def test_drop_keeps_a_pin_that_names_the_field(self) -> None:
        keep = [
            (
                "WSFS Bank SportsPlex",
                "Somers Point",
                "NJ",
                39.32,
                -74.6,
                self._hit_at(
                    "WSFS Bank SportsPlex",
                    "WSFS Bank SportsPlex, Somers Point, NJ 08244, United States",
                    39.32,
                    -74.6,
                    "NJ",
                    city="Somers Point",
                ),
            ),
            (
                "Zion's Bank Indoor West",
                "Herriman",
                "UT",
                40.51,
                -112.03,
                self._hit_at(
                    "Zion's Bank Indoor West",
                    "Zion's Bank Indoor West, Herriman, UT 84096, United States",
                    40.51,
                    -112.03,
                    "UT",
                    city="Herriman",
                ),
            ),
            (
                "Woodland High School",
                "Charleston",
                "SC",
                32.8,
                -79.95,
                self._hit_at(
                    "Woodland High School",
                    "Woodland High School, Charleston, SC 29407, United States",
                    32.8,
                    -79.95,
                    "SC",
                    city="Charleston",
                ),
            ),
            (
                "Voigt Soccer Park",
                "Brookfield",
                "WI",
                43.06,
                -88.12,
                self._hit_at(
                    "Voigt Soccer Park",
                    "Voigt Soccer Park, Brookfield, WI 53045, United States",
                    43.06,
                    -88.12,
                    "WI",
                    city="Brookfield",
                ),
            ),
        ]

        def fake(latitude: float, longitude: float) -> SoccerComplexHit:
            if abs(latitude - 30.1) < 1e-6 and abs(longitude - (-81.5)) < 1e-6:
                return self._hit_at(
                    "Probe Manual Park",
                    "Probe Manual Park, Tampa, FL 33601, United States",
                    30.1,
                    -81.5,
                    "FL",
                    city="Tampa",
                )
            for _name, _city, _state, lat, lon, hit in keep:
                if abs(lat - latitude) < 1e-6 and abs(lon - longitude) < 1e-6:
                    return hit
            raise AssertionError(f"unexpected lookup {latitude}, {longitude}")

        for name, city, state, _latitude, _longitude, _hit in keep:
            self._add_mls_complex(name, city, state)
        with Session(self.engine) as session:
            for name, city, state, latitude, longitude, _hit in keep:
                session.add(self._manual_pin(name, city, state, latitude, longitude))
            session.commit()
            before = self._games(session)
        with patch.object(script, "reverse_geocode_place", side_effect=fake):
            with Session(self.engine) as session:
                self.assertEqual(script.drop_failed_pins(session, write=True, sleep=0), 0)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            for name, city, state, latitude, longitude, _hit in keep:
                pin = session.get(VenueFieldPoint, make_venue_key(name, city, state))
                assert pin is not None
                self.assertEqual(pin.latitude, latitude)
                self.assertEqual(pin.longitude, longitude)

    def test_drop_leaves_a_pin_when_the_place_cannot_be_read(self) -> None:
        self._add_mls_complex("Florham Park", "Austin", "TX")
        with Session(self.engine) as session:
            session.add(self._manual_pin("Florham Park", "Austin", "TX", 30.35, -97.75))
            session.commit()
            before = self._games(session)

        def explode(latitude: float, longitude: float) -> SoccerComplexHit:
            raise PlacesUnavailable()

        with (
            patch.object(script, "reverse_geocode_place", side_effect=explode),
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("dry run")),
            patch.object(script.time, "sleep", return_value=None),
        ):
            with Session(self.engine) as session:
                code = script.drop_failed_pins(session, write=True, sleep=0)
        self.assertEqual(code, 1)
        with Session(self.engine) as session:
            self.assertEqual(self._games(session), before)
            pin = session.get(VenueFieldPoint, make_venue_key("Florham Park", "Austin", "TX"))
            assert pin is not None
            self.assertEqual(pin.latitude, 30.35)

    def test_drop_rolls_back_when_a_game_row_changes(self) -> None:
        self._add_mls_complex("Florham Park", "Austin", "TX")
        with Session(self.engine) as session:
            session.add(self._manual_pin("Florham Park", "Austin", "TX", 30.35, -97.75))
            session.commit()
        hit = self._hit_at(
            "Florham Park Drive",
            "Florham Park Drive, Austin, TX 78731, United States",
            30.35,
            -97.75,
            "TX",
            city="Austin",
        )
        calls = {"n": 0}
        real_rows = script._game_rows

        def changed(session: Session):
            calls["n"] += 1
            rows = real_rows(session)
            if calls["n"] >= 2:
                return [*rows, ("changed",)]
            return rows

        with (
            patch.object(script, "reverse_geocode_place", return_value=hit),
            patch.object(script, "_game_rows", side_effect=changed),
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("dry run")),
        ):
            with Session(self.engine) as session:
                with self.assertRaises(SystemExit) as caught:
                    script.drop_failed_pins(session, write=True, sleep=0)
        self.assertIn("Nothing was removed", str(caught.exception))
        with Session(self.engine) as session:
            pin = session.get(VenueFieldPoint, make_venue_key("Florham Park", "Austin", "TX"))
            assert pin is not None
            self.assertEqual(pin.latitude, 30.35)
            ecnl = session.scalars(select(ScheduleGame).where(ScheduleGame.venue_name == "Probe ECNL Only Park")).one()
            self.assertEqual(ecnl.home_score, 6)
            self.assertEqual(ecnl.venue_name, "Probe ECNL Only Park")

    def test_drop_failed_flag_does_not_start_the_dry_run(self) -> None:
        seen: dict[str, object] = {}

        def fake_drop(session: Session, *, write: bool, sleep: float) -> int:
            seen["write"] = write
            seen["sleep"] = sleep
            seen["session"] = session
            return 0

        class _Session:
            def close(self) -> None:
                seen["closed"] = True

        fake = _Session()
        with (
            patch.object(script, "drop_failed_pins", side_effect=fake_drop),
            patch.object(script, "apply_snapshot", side_effect=AssertionError("save")),
            patch.object(script, "dry_run", side_effect=AssertionError("lookup")),
            patch.object(script, "SessionLocal", return_value=fake),
        ):
            self.assertEqual(script.main(["--drop-failed"]), 0)
            self.assertFalse(seen["write"])
            self.assertEqual(seen["sleep"], 0.2)
            self.assertEqual(script.main(["--drop-failed", "--apply"]), 0)
        self.assertTrue(seen["write"])
        self.assertIs(seen["session"], fake)
        self.assertTrue(seen["closed"])
        with (
            patch.object(script, "apply_snapshot", return_value=0) as save,
            patch.object(script, "drop_failed_pins", side_effect=AssertionError("drop")),
            patch.object(script, "dry_run", side_effect=AssertionError("lookup")),
            patch.object(script, "SessionLocal", return_value=fake),
        ):
            self.assertEqual(script.main(["--apply"]), 0)
        save.assert_called_once()

    def test_drop_refuses_to_look_up_without_a_key(self) -> None:
        self._add_mls_complex("Florham Park", "Austin", "TX")
        with Session(self.engine) as session:
            session.add(self._manual_pin("Florham Park", "Austin", "TX", 30.35, -97.75))
            session.commit()
        os.environ.pop("GEOAPIFY_API_KEY", None)
        with patch.object(script, "reverse_geocode_place", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                code = script.drop_failed_pins(session, write=True, sleep=0)
        self.assertEqual(code, 1)
        with Session(self.engine) as session:
            pin = session.get(VenueFieldPoint, make_venue_key("Florham Park", "Austin", "TX"))
            assert pin is not None
            self.assertEqual(pin.latitude, 30.35)


if __name__ == "__main__":
    unittest.main()
