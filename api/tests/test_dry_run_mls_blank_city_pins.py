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

from collections import Counter

from app import places
from app.locations import make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import PlacesUnavailable, SoccerComplexHit, names_match, soccer_complex_query

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dry_run_mls_blank_city_pins.py"
KNOWN_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dry_run_mls_complex_pins.py"
FAKE_KEY = "unit-test-geoapify-key-not-a-secret"


def _load_script():
    spec = importlib.util.spec_from_file_location("dry_run_mls_blank_city_pins", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _load_known():
    spec = importlib.util.spec_from_file_location("dry_run_mls_complex_pins_rule", KNOWN_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


known = _load_known()


def _hit(
    name: str = "Probe Open Soccer Complex",
    city: str = "Tampa",
    state: str = "FL",
    address: str = "100 Kickoff Way, Tampa, FL 33601, United States",
) -> SoccerComplexHit:
    return SoccerComplexHit(
        name=name,
        formatted_address=address,
        latitude=27.9506,
        longitude=-82.4572,
        place_id="a1b2c3d4e5f67890",
        kind="venue",
        state=state,
        city=city,
    )


def _place(name: str, city: str, hit_name: str, address: str, kind: str) -> dict:
    return {
        "name": name,
        "inferred_city": city,
        "top_hit_name": hit_name,
        "formatted_address": address,
        "geocode_kind": kind,
    }


class PlaceNameTests(unittest.TestCase):
    def test_apply_uses_the_known_city_place_rule(self) -> None:
        self.assertTrue(names_match("Veterans Memorial", "Veterans Memorial"))
        self.assertTrue(names_match("Wilder", "Wilder Apartments"))
        self.assertTrue(names_match("WSFS Bank SportsPlex", "WSFS Bank SportsPlex"))
        self.assertTrue(names_match("Zion's Bank Indoor West", "Zion's Bank Indoor West"))
        cases = [
            (
                "veterans in abington",
                _place(
                    "Weymouth High School",
                    "Weymouth",
                    "Veterans Memorial",
                    "Veterans Memorial, Abington, MA 02351, United States",
                    "venue",
                ),
                "different place",
            ),
            (
                "veterans same name in abington",
                _place(
                    "Veterans Memorial",
                    "Weymouth",
                    "Veterans Memorial",
                    "Veterans Memorial, Abington, MA 02351, United States",
                    "venue",
                ),
                "different city",
            ),
            (
                "wilder apartments in bluff springs",
                _place(
                    "Leander Soccer Complex",
                    "Leander",
                    "Wilder Apartments",
                    "Wilder Apartments, Bluff Springs, TX 78602, United States",
                    "venue",
                ),
                "different place",
            ),
            (
                "wilder name in bluff springs",
                _place(
                    "Wilder",
                    "Leander",
                    "Wilder Apartments",
                    "Wilder Apartments, Bluff Springs, TX 78602, United States",
                    "building",
                ),
                "different city",
            ),
            (
                "wsfs town center",
                _place(
                    "WSFS Bank SportsPlex",
                    "Somers Point",
                    "Somers Point",
                    "Somers Point, NJ 08244, United States",
                    "city",
                ),
                "town or city center",
            ),
            (
                "zion west street",
                _place(
                    "Zion's Bank Indoor West",
                    "Herriman",
                    "West 2600 West",
                    "West 2600 West, Herriman, UT 84096, United States",
                    "venue",
                ),
                "street or trail",
            ),
            (
                "veterans in weymouth",
                _place(
                    "Veterans Memorial",
                    "Weymouth",
                    "Veterans Memorial",
                    "Veterans Memorial, Weymouth, MA 02188, United States",
                    "venue",
                ),
                None,
            ),
            (
                "wilder in leander",
                _place(
                    "Wilder",
                    "Leander",
                    "Wilder",
                    "Wilder, Leander, TX 78641, United States",
                    "venue",
                ),
                None,
            ),
            (
                "wsfs the plex",
                _place(
                    "WSFS Bank SportsPlex",
                    "Somers Point",
                    "WSFS Bank SportsPlex",
                    "WSFS Bank SportsPlex, Somers Point, NJ 08244, United States",
                    "venue",
                ),
                None,
            ),
            (
                "zion the field",
                _place(
                    "Zion's Bank Indoor West",
                    "Herriman",
                    "Zion's Bank Indoor West",
                    "Zion's Bank Indoor West, Herriman, UT 84096, United States",
                    "venue",
                ),
                None,
            ),
        ]
        for label, row, expected in cases:
            with self.subTest(label):
                adapted = {
                    "name": row["name"],
                    "city": row["inferred_city"],
                    "top_hit_name": row["top_hit_name"],
                    "formatted_address": row["formatted_address"],
                    "geocode_kind": row["geocode_kind"],
                }
                self.assertEqual(script._place_skip_reason(row), expected)
                self.assertEqual(known._place_skip_reason(adapted), expected)


class InferHomeTests(unittest.TestCase):
    def test_the_city_played_most_often_wins_and_a_tie_sorts_first(self) -> None:
        home = script._infer_home(Counter({("Tampa", "FL"): 3, ("Tampa", "GA"): 1, ("Ocala", "FL"): 2}))
        self.assertEqual(home, ("Tampa", "FL", ""))
        tied = script._infer_home(Counter({("Zebulon", "NC"): 2, ("Apex", "NC"): 2}))
        self.assertEqual(tied, ("Apex", "NC", ""))
        state_tie = script._infer_home(Counter({("Tampa", "GA"): 1, ("Tampa", "FL"): 1}))
        self.assertEqual(state_tie, ("Tampa", "FL", ""))

    def test_a_missing_city_or_a_city_with_no_state_is_skipped(self) -> None:
        missing = script._infer_home(None)
        self.assertEqual(missing[0], "")
        self.assertEqual(missing[1], "")
        self.assertIn("filled-city", missing[2])
        blank_state = script._infer_home(Counter({("Tampa", ""): 4}))
        self.assertEqual(blank_state[0], "Tampa")
        self.assertEqual(blank_state[1], "")
        self.assertIn("no state", blank_state[2])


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
            lonely = self._team(session, "Probe Lonely")
            host = self._team(session, "Probe Visitor Host")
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
                    self._game(home, away, "Probe City Park South", "mls-assist", "Tampa", "FL", kick, 1, 0),
                    self._game(home, away, "Probe Seldom Park", "mls-assist", "Ocala", "FL", kick, 0, 1),
                    self._game(alpha, away, "Probe Alpha Home", "mls-assist", "Orlando", "FL", kick, 1, 0),
                    self._game(zeta, away, "Probe Zeta Home", "mls-assist", "Miami", "FL", kick, 2, 0),
                    self._game(lonely, away, "Probe Lonely Park", "mls-assist", "", "", kick, 1, 1),
                    self._game(host, home, "Probe Awaytown Park", "mls-assist", "Dallas", "TX", kick, 1, 0),
                    self._game(home, away, "Probe Decoy Park", "athleteone", "Decoy", "NY", kick, 8, 8),
                    self._game(home, away, "Probe Dry Spacing", "mls-assist", "   ", "FL", kick, 0, 0),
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

        def fake(name: str, city: str, state: str):
            calls.append((name, city, state))
            self.assertNotIn("Probe", city)
            return None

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
        self.assertEqual(
            calls,
            [
                ("Probe Dry Spacing", "Tampa", "FL"),
                ("Probe Open Park", "Tampa", "FL"),
                ("Probe Tie Park", "Orlando", "FL"),
            ],
        )
        printed = "".join(lines)
        self.assertIn(
            "name\thome_team\tinferred_city\tinferred_state\tgames\ttop_hit\taddress\thit_city\thit_state\tlatitude\tlongitude",
            printed,
        )
        self.assertIn("Probe Open Park\tProbe Dry Home\tTampa\tFL\t2\t", printed)
        self.assertIn("Probe Tie Park\tProbe Alpha\tOrlando\tFL\t2\t", printed)
        self.assertIn(
            "skipped\tProbe Lonely Park\tProbe Lonely\t\t\t1\t\t\t\t\tno filled-city MLS home game for this team",
            printed,
        )
        self.assertIn("skipped\tProbe Academy Field\tProbe Other Home\t", printed)
        self.assertNotIn("Probe Zeta", printed)
        self.assertNotIn("Probe City Park", printed)
        self.assertNotIn("Probe ECNL Only Park", printed)
        self.assertNotIn("Decoy", printed)
        self.assertNotIn("Dallas", printed)
        self.assertNotIn("Ocala", printed)
        self.assertNotIn("Miami", printed)
        self.assertNotIn("\tTBD\t", printed)
        self.assertNotIn(FAKE_KEY, printed)
        payload = json.loads(self.snapshot.read_text())
        self.assertEqual(payload["provider"], "geoapify")
        self.assertEqual(payload["counts"]["candidates"], 8)
        self.assertEqual(payload["counts"]["misses"], 3)
        self.assertEqual(payload["counts"]["skipped"], 5)
        self.assertNotIn(FAKE_KEY, self.snapshot.read_text())
        open_row = next(row for row in payload["complexes"] if row["name"] == "Probe Open Park")
        self.assertEqual(open_row["query"], soccer_complex_query("Probe Open Park", "Tampa", "FL"))
        self.assertNotIn("Probe Dry Home", open_row["query"])
        self.assertEqual(open_row["inferred_city"], "Tampa")
        self.assertEqual(open_row["inferred_state"], "FL")
        self.assertEqual(open_row["complex_state"], "FL")
        self.assertFalse(open_row["skipped"])
        tie_row = next(row for row in payload["complexes"] if row["name"] == "Probe Tie Park")
        self.assertEqual(tie_row["query"], "Probe Tie Park, Orlando, FL, soccer")
        self.assertEqual(tie_row["inferred_city"], "Orlando")
        self.assertEqual(tie_row["inferred_state"], "FL")
        self.assertEqual(tie_row["complex_state"], "")
        self.assertNotIn("Probe Alpha", tie_row["query"])
        lonely = next(row for row in payload["complexes"] if row["name"] == "Probe Lonely Park")
        self.assertTrue(lonely["skipped"])
        self.assertEqual(lonely["query"], "")
        self.assertIsNone(lonely["latitude"])
        self.assertIn("filled-city", lonely["skip_reason"])
        for row in payload["complexes"]:
            self.assertNotIn(row["home_team"], row["query"])

    def test_a_shared_state_skips_a_different_state_and_apply_does_not_write_it(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Open Park":
                return _hit(state="GA", city="Atlanta")
            return None

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                before = self._stored(session, "Probe Open Park - Field 1", "mls-assist")
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        printed = "".join(lines)
        self.assertIn(
            "skipped\tProbe Open Park\tProbe Dry Home\tTampa\tFL\t2\tProbe Open Soccer Complex\t"
            "100 Kickoff Way, Tampa, FL 33601, United States\tAtlanta\tGA",
            printed,
        )
        self.assertNotIn("27.950600", printed)
        row = next(item for item in json.loads(self.snapshot.read_text())["complexes"] if item["name"] == "Probe Open Park")
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "GA")
        self.assertEqual(row["hit_city"], "Atlanta")
        self.assertEqual(row["inferred_state"], "FL")
        self.assertIsNone(row["latitude"])
        self.assertIsNone(row["longitude"])
        self.assertNotIn("Probe Dry Home", row["query"])
        self.assertNotIn("27.9506", self.snapshot.read_text())
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist"), before)
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Tampa", "FL")))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "", "FL")))

    def test_a_hit_with_no_state_is_skipped_when_the_complex_has_one(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Open Park":
                return _hit(state="")
            return None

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
        row = next(item for item in json.loads(self.snapshot.read_text())["complexes"] if item["name"] == "Probe Open Park")
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "")
        self.assertIsNone(row["latitude"])

    def test_apply_saves_a_manual_pin_and_writes_city_and_state_on_the_mls_group(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Open Park":
                return _hit()
            return None

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        with patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")), patch(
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
                self.assertEqual(self._stored(session, "Probe Decoy Park", "athleteone")[0][2:6], ("Decoy", "NY", 8, 8))
                self.assertEqual(self._stored(session, "Probe Seldom Park", "mls-assist")[0][2:4], ("Ocala", "FL"))
                self.assertEqual(self._stored(session, "Probe Awaytown Park", "mls-assist")[0][2:4], ("Dallas", "TX"))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Tie Park", "Tampa", "FL")))

    def test_a_hit_with_no_city_saves_the_pin_and_leaves_games_alone(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Open Park":
                return _hit(city="")
            return None

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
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
        def fake(name: str, city: str, state: str):
            if name == "Probe Open Park":
                return _hit(state="Florida")
            return None

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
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

    def test_inferred_home_keeps_a_matching_hit_when_the_blank_games_have_no_state(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Tie Park":
                self.assertEqual((city, state), ("Orlando", "FL"))
                self.assertNotIn("Probe Alpha", name)
                return _hit(
                    name="Probe Tie Park",
                    city="Orlando",
                    state="FL",
                    address="Probe Tie Park, Orlando, FL 32801, United States",
                )
            return None

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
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
                self.assertEqual(self._stored(session, "Probe Zeta Home", "mls-assist")[0][2:4], ("Miami", "FL"))
                self.assertEqual(self._stored(session, "Probe Alpha Home", "mls-assist")[0][2:4], ("Orlando", "FL"))

    def test_a_different_hit_state_is_skipped_when_the_blank_games_have_no_state(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Tie Park":
                self.assertEqual((city, state), ("Orlando", "FL"))
                return _hit(name="New York Street", city="New York", state="NY")
            return None

        with (
            patch.object(script, "lookup_soccer_complex", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertIn("\tNew York\tNY", "".join(lines))
        self.assertIn("skipped\tProbe Tie Park\t", "".join(lines))
        row = next(item for item in json.loads(self.snapshot.read_text())["complexes"] if item["name"] == "Probe Tie Park")
        self.assertTrue(row["skipped"])
        self.assertEqual(row["hit_state"], "NY")
        self.assertEqual(row["inferred_city"], "Orlando")
        self.assertEqual(row["inferred_state"], "FL")
        self.assertIsNone(row["latitude"])
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                self.assertEqual(self._stored(session, "Probe Tie Park", "mls-assist")[0][2:4], ("", ""))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Tie Park", "New York", "NY")))

    def test_home_city_ignores_blank_cities_away_games_and_ecnl(self) -> None:
        with Session(self.engine) as session:
            found = script._home_places(session)
        dry = found["Probe Dry Home"]
        self.assertEqual(dry[("Tampa", "FL")], 2)
        self.assertEqual(dry[("Ocala", "FL")], 1)
        self.assertNotIn(("Dallas", "TX"), dry)
        self.assertNotIn(("Decoy", "NY"), dry)
        self.assertTrue(all(city.strip() for city, _state in dry))
        self.assertNotIn("Probe Lonely", found)
        self.assertNotIn("Probe Other Home", found)
        self.assertEqual(script._infer_home(dry), ("Tampa", "FL", ""))
        self.assertEqual(found["Probe Alpha"], Counter({("Orlando", "FL"): 1}))
        self.assertEqual(found["Probe Visitor Host"], Counter({("Dallas", "TX"): 1}))

    def test_geoapify_text_is_the_complex_city_state_and_soccer(self) -> None:
        places._CITY_POINTS.clear()
        seen: list[tuple[str, str, object]] = []

        def fake(text: str, limit: str, bias=None):
            seen.append((text, limit, bias))
            self.assertNotIn("Probe Dry Home", text)
            self.assertNotIn("Probe Alpha", text)
            self.assertNotIn("Probe Other Home", text)
            if text in {"Tampa, FL", "Orlando, FL"}:
                city, state = text.split(", ")
                latitude = 27.95 if city == "Tampa" else 28.54
                longitude = -82.46 if city == "Tampa" else -81.38
                return [
                    {
                        "city": city,
                        "state_code": state,
                        "result_type": "city",
                        "lat": latitude,
                        "lon": longitude,
                        "formatted": f"{text}, United States",
                    }
                ]
            self.assertTrue(text.endswith(", soccer"))
            if text == "Probe Open Park, Tampa, FL, soccer":
                return [
                    {
                        "name": "Probe Open Soccer Complex",
                        "lat": 27.9506,
                        "lon": -82.4572,
                        "formatted": "100 Kickoff Way, Tampa, FL 33601, United States",
                        "state_code": "FL",
                        "city": "Tampa",
                        "result_type": "amenity",
                    }
                ]
            if text == "Probe Tie Park, Orlando, FL, soccer":
                return [
                    {
                        "name": "Tie Park Soccer",
                        "lat": 28.54,
                        "lon": -81.38,
                        "formatted": "1 Kick Way, Orlando, FL 32801, United States",
                        "state_code": "FL",
                        "result_type": "amenity",
                    }
                ]
            return []

        with (
            patch("app.places._geocode_rows", side_effect=fake),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.dry_run(session, sleep=0, snapshot_path=self.snapshot), 0)
        self.assertEqual(
            [item[0] for item in seen],
            [
                "Tampa, FL",
                "Probe Dry Spacing, Tampa, FL, soccer",
                "Probe Open Park, Tampa, FL, soccer",
                "Orlando, FL",
                "Probe Tie Park, Orlando, FL, soccer",
            ],
        )
        self.assertEqual(seen[1][1], "1")
        self.assertEqual(seen[1][2], (27.95, -82.46))
        self.assertEqual(seen[2][2], (27.95, -82.46))
        self.assertEqual(seen[4][2], (28.54, -81.38))
        printed = "".join(lines)
        self.assertIn(
            "Probe Open Park\tProbe Dry Home\tTampa\tFL\t2\tProbe Open Soccer Complex\t"
            "100 Kickoff Way, Tampa, FL 33601, United States\tTampa\tFL\t27.950600\t-82.457200",
            printed,
        )
        self.assertIn(
            "Probe Tie Park\tProbe Alpha\tOrlando\tFL\t2\tTie Park Soccer\t"
            "1 Kick Way, Orlando, FL 32801, United States\t\tFL\t28.540000\t-81.380000",
            printed,
        )
        payload = json.loads(self.snapshot.read_text())
        open_row = next(row for row in payload["complexes"] if row["name"] == "Probe Open Park")
        self.assertEqual(open_row["hit_city"], "Tampa")
        self.assertEqual(open_row["hit_state"], "FL")
        self.assertEqual(open_row["latitude"], 27.9506)
        self.assertFalse(open_row["skipped"])
        tie_row = next(row for row in payload["complexes"] if row["name"] == "Probe Tie Park")
        self.assertEqual(tie_row["hit_city"], "")
        self.assertEqual(tie_row["city"], "")
        self.assertEqual(tie_row["hit_state"], "FL")
        self.assertEqual(tie_row["formatted_address"], "1 Kick Way, Orlando, FL 32801, United States")
        self.assertEqual(tie_row["latitude"], 28.54)

    def test_apply_skips_a_pin_added_after_the_dry_run(self) -> None:
        def fake(name: str, city: str, state: str):
            if name == "Probe Open Park":
                return _hit()
            return None

        with patch.object(script, "lookup_soccer_complex", side_effect=fake), patch("app.places._get", side_effect=AssertionError("geocode")):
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
                    "inferred_city": "Tampa",
                    "inferred_state": "FL",
                    "city": "Atlanta",
                    "state": "GA",
                    "hit_city": "Atlanta",
                    "hit_state": "GA",
                    "latitude": 33.7,
                    "longitude": -84.4,
                    "skipped": True,
                },
                {
                    "name": "Probe Tie Park",
                    "venue_key": make_venue_key("Probe Tie Park", "", ""),
                    "inferred_city": "Orlando",
                    "inferred_state": "FL",
                    "city": "New York",
                    "state": "NY",
                    "hit_city": "New York",
                    "hit_state": "NY",
                    "latitude": 40.7,
                    "longitude": -74.0,
                    "skipped": False,
                },
            ],
        }
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with patch("app.places._get", side_effect=AssertionError("geocode")):
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Open Park", "Atlanta", "GA")))
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Tie Park", "New York", "NY")))
                self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2:4], ("   ", "fl"))
                self.assertEqual(self._stored(session, "Probe Tie Park", "mls-assist")[0][2:4], ("", ""))

    def test_apply_writes_only_a_hit_that_names_the_field(self) -> None:
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        with Session(self.engine) as session:
            home = session.scalars(select(ScheduleTeam).where(ScheduleTeam.name == "Probe Dry Home")).one()
            away = session.scalars(select(ScheduleTeam).where(ScheduleTeam.name == "Probe Dry Away")).one()
            veterans = self._game(home, away, "Veterans Memorial", "mls-assist", "", "MA", kick, 1, 0)
            veterans.field_name = "Keep Me"
            leander = self._game(home, away, "Leander Soccer Complex", "mls-assist", "", "TX", kick, 2, 0)
            wilder = self._game(home, away, "Wilder", "mls-assist", "", "TX", kick, 3, 0)
            wsfs = self._game(home, away, "WSFS Bank SportsPlex", "mls-assist", "", "NJ", kick, 4, 0)
            zion = self._game(home, away, "Zion's Bank Indoor West", "mls-assist", "", "UT", kick, 5, 0)
            kept = self._game(home, away, "Probe Kept Field", "mls-assist", "", "FL", kick, 6, 0)
            kept.field_name = "Keep Me"
            session.add_all([veterans, leander, wilder, wsfs, zion, kept])
            session.commit()

        def row(
            name: str,
            inferred_city: str,
            inferred_state: str,
            hit_name: str,
            address: str,
            kind: str,
            hit_city: str,
            hit_state: str,
            latitude: float,
            longitude: float,
            *,
            skipped: bool = False,
        ) -> dict:
            return {
                "name": name,
                "venue_key": make_venue_key(name, "", inferred_state),
                "inferred_city": inferred_city,
                "inferred_state": inferred_state,
                "top_hit_name": hit_name,
                "formatted_address": address,
                "geocode_kind": kind,
                "city": hit_city,
                "state": hit_state,
                "hit_city": hit_city,
                "hit_state": hit_state,
                "latitude": latitude,
                "longitude": longitude,
                "skipped": skipped,
            }

        payload = {
            "complete": True,
            "complexes": [
                row(
                    "Veterans Memorial",
                    "Weymouth",
                    "MA",
                    "Veterans Memorial",
                    "Veterans Memorial, Abington, MA 02351, United States",
                    "venue",
                    "Abington",
                    "MA",
                    42.104,
                    -70.945,
                ),
                row(
                    "Leander Soccer Complex",
                    "Leander",
                    "TX",
                    "Wilder Apartments",
                    "Wilder Apartments, Bluff Springs, TX 78602, United States",
                    "venue",
                    "Bluff Springs",
                    "TX",
                    30.441,
                    -97.853,
                ),
                row(
                    "Wilder",
                    "Leander",
                    "TX",
                    "Wilder Apartments",
                    "Wilder Apartments, Bluff Springs, TX 78602, United States",
                    "building",
                    "Bluff Springs",
                    "TX",
                    30.442,
                    -97.854,
                ),
                row(
                    "WSFS Bank SportsPlex",
                    "Somers Point",
                    "NJ",
                    "Somers Point",
                    "Somers Point, NJ 08244, United States",
                    "city",
                    "Somers Point",
                    "NJ",
                    39.3176,
                    -74.5946,
                ),
                row(
                    "Zion's Bank Indoor West",
                    "Herriman",
                    "UT",
                    "West 2600 West",
                    "West 2600 West, Herriman, UT 84096, United States",
                    "venue",
                    "Herriman",
                    "UT",
                    40.514,
                    -112.033,
                ),
                row(
                    "Probe Tie Park",
                    "Orlando",
                    "FL",
                    "Probe Tie Park",
                    "Probe Tie Park, Orlando, FL 32801, United States",
                    "venue",
                    "Orlando",
                    "NY",
                    28.54,
                    -81.38,
                ),
                row(
                    "Probe Kept Field",
                    "Tampa",
                    "FL",
                    "Probe Kept Field",
                    "Probe Kept Field, Tampa, FL 33601, United States",
                    "venue",
                    "Tampa",
                    "FL",
                    27.9506,
                    -82.4572,
                ),
            ],
        }
        self.assertIsNone(script._place_skip_reason(payload["complexes"][-1]))
        self.assertTrue(script._state_blocked(payload["complexes"][-2], 28.54, -81.38))
        self.snapshot.write_text(json.dumps(payload), encoding="utf-8")
        with (
            patch.object(script, "lookup_soccer_complex", side_effect=AssertionError("geocode")),
            patch("app.places._get", side_effect=AssertionError("geocode")),
            patch("sys.stdout") as stdout,
        ):
            lines: list[str] = []
            stdout.write.side_effect = lambda text: lines.append(text)
            with Session(self.engine) as session:
                self.assertEqual(script.apply_snapshot(session, self.snapshot), 0)
        printed = "".join(lines)
        self.assertIn("skip\tVeterans Memorial\tWeymouth\tMA\tdifferent city", printed)
        self.assertIn("skip\tLeander Soccer Complex\tLeander\tTX\tdifferent place", printed)
        self.assertIn("skip\tWilder\tLeander\tTX\tdifferent city", printed)
        self.assertIn("skip\tWSFS Bank SportsPlex\tSomers Point\tNJ\ttown or city center", printed)
        self.assertIn("skip\tZion's Bank Indoor West\tHerriman\tUT\tstreet or trail", printed)
        self.assertNotIn("skip\tProbe Tie Park", printed)
        self.assertIn("save\tProbe Kept Field\tTampa\tFL\t27.950600\t-82.457200", printed)
        self.assertNotIn(FAKE_KEY, printed)
        with Session(self.engine) as session:
            pins = session.scalars(select(VenueFieldPoint)).all()
            self.assertEqual([pin.venue_name for pin in pins], ["Probe Kept Field"])
            pin = pins[0]
            self.assertEqual(pin.pin_rule, "manual")
            self.assertEqual(pin.geocode_kind, "manual")
            self.assertEqual(pin.status, "found")
            self.assertIsNone(pin.provider)
            self.assertIsNone(pin.place_id)
            self.assertIsNone(pin.formatted_address)
            self.assertEqual(pin.city, "Tampa")
            self.assertEqual(pin.state, "FL")
            self.assertEqual(pin.latitude, 27.9506)
            self.assertEqual(pin.longitude, -82.4572)
            self.assertEqual(self._stored(session, "Probe Kept Field", "mls-assist"), [("Probe Kept Field", "Keep Me", "Tampa", "FL", 6, 0, None, None, None, None)])
            self.assertEqual(self._stored(session, "Veterans Memorial", "mls-assist"), [("Veterans Memorial", "Keep Me", "", "MA", 1, 0, None, None, None, None)])
            self.assertEqual(self._stored(session, "Leander Soccer Complex", "mls-assist")[0][2:6], ("", "TX", 2, 0))
            self.assertEqual(self._stored(session, "Wilder", "mls-assist")[0][2:6], ("", "TX", 3, 0))
            self.assertEqual(self._stored(session, "WSFS Bank SportsPlex", "mls-assist")[0][2:6], ("", "NJ", 4, 0))
            self.assertEqual(self._stored(session, "Zion's Bank Indoor West", "mls-assist")[0][2:6], ("", "UT", 5, 0))
            self.assertEqual(self._stored(session, "Probe Tie Park", "mls-assist")[0][2:4], ("", ""))
            self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "mls-assist")[0][2:4], ("   ", "fl"))
            self.assertEqual(self._stored(session, "Probe Open Park - Field 1", "athleteone")[0][1:6], ("Keep Me", "", "", 4, 4))
            self.assertEqual(self._stored(session, "Probe ECNL Only Park", "athleteone")[0][0], "Probe ECNL Only Park")
            self.assertEqual(self._stored(session, "Probe ECNL Only Park", "athleteone")[0][2:6], ("", "", 6, 1))
            for name, city, state in (
                ("Veterans Memorial", "Abington", "MA"),
                ("Veterans Memorial", "Weymouth", "MA"),
                ("Veterans Memorial", "", "MA"),
                ("Leander Soccer Complex", "Bluff Springs", "TX"),
                ("Leander Soccer Complex", "Leander", "TX"),
                ("Leander Soccer Complex", "", "TX"),
                ("Wilder", "Bluff Springs", "TX"),
                ("Wilder", "Leander", "TX"),
                ("Wilder", "", "TX"),
                ("WSFS Bank SportsPlex", "Somers Point", "NJ"),
                ("WSFS Bank SportsPlex", "", "NJ"),
                ("Zion's Bank Indoor West", "Herriman", "UT"),
                ("Zion's Bank Indoor West", "", "UT"),
                ("Probe Tie Park", "Orlando", "FL"),
                ("Probe Tie Park", "New York", "NY"),
                ("Probe Tie Park", "", "FL"),
                ("Probe Kept Field", "", "FL"),
            ):
                self.assertIsNone(session.get(VenueFieldPoint, make_venue_key(name, city, state)))

    def test_lookup_failure_writes_no_snapshot_and_no_pin(self) -> None:
        def explode(name: str, city: str, state: str):
            raise PlacesUnavailable()

        with patch.object(script, "lookup_soccer_complex", side_effect=explode), patch("app.places._get", side_effect=AssertionError("geocode")):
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
