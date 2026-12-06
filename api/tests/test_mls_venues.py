"""MLS city copy and the park check. Geoapify is mocked."""

from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import engine, ensure_mls_columns
from app.locations import make_venue_key
from app.mls_next import parse_standings, upsert_parsed
from app.mls_venues import pass_mls_fields
from app.models import Base, Club, ConferenceStanding, ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import FieldLookup, GeocodeHit, NamedFieldLookup, PIN_RULE_MANUAL
from tests.test_mls_next import AWAY_TEAM, MLS_TEAM, _payload

HOME = "Probe Pin Home"
AWAY = "Probe Pin Home Away"
ECNL = "Probe Pin ECNL"
ECNL_2 = "Probe Pin ECNL 2"
SHARED = "Probe Patton Park"
NAMED = "Probe IMG Academy Field"
SEVERAL = "Probe Centennial High School"
DOWNTOWN = (30.3322, -81.6557)
HODGES = (30.1395, -81.4480)
BRADENTON = (27.395, -82.485)


def _hit(name: str, city: str, state: str, point: tuple[float, float]) -> GeocodeHit:
    latitude, longitude = point
    return GeocodeHit(
        place_id=None,
        formatted_address=f"{name}, {city}, {state}",
        latitude=latitude,
        longitude=longitude,
        kind="venue",
    )


def _park(name: str, city: str, state: str, point: tuple[float, float]) -> dict:
    latitude, longitude = point
    return {
        "name": name,
        "result_type": "amenity",
        "category": "sport.sports_centre",
        "state_code": state,
        "city": city,
        "lat": latitude,
        "lon": longitude,
        "formatted": f"{name}, {city}, {state}",
    }


class NamedFieldLookupTests(unittest.TestCase):
    def test_city_center_is_not_a_field(self) -> None:
        city = {
            "name": "Jacksonville",
            "result_type": "city",
            "state_code": "FL",
            "city": "Jacksonville",
            "lat": DOWNTOWN[0],
            "lon": DOWNTOWN[1],
            "formatted": "Jacksonville, Florida, United States",
        }
        with patch("app.places._geocode_rows", return_value=[city]):
            from app.places import lookup_named_field

            found = lookup_named_field(NAMED)
        self.assertEqual(found.outcome, "rejected")
        self.assertIsNone(found.hit)

    def test_one_park_is_kept_and_two_distant_parks_stay_blank(self) -> None:
        from app.places import lookup_named_field

        near = _park(NAMED, "Bradenton", "FL", BRADENTON)
        with patch("app.places._geocode_rows", return_value=[near]):
            found = lookup_named_field(NAMED)
        self.assertEqual(found.outcome, "accepted")
        self.assertEqual(found.city, "Bradenton")
        self.assertEqual(found.state, "FL")
        assert found.hit is not None
        self.assertEqual(found.hit.latitude, BRADENTON[0])

        far = _park(NAMED, "Seattle", "WA", (47.6, -122.3))
        with patch("app.places._geocode_rows", return_value=[near, far]):
            split = lookup_named_field(NAMED)
        self.assertEqual(split.outcome, "ambiguous")
        self.assertIsNone(split.hit)


class MlsFieldPassTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        ensure_mls_columns()
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        names = [HOME, AWAY, ECNL, ECNL_2, MLS_TEAM, AWAY_TEAM, "Probe MLS Flex"]
        with Session(engine) as session:
            team_ids = list(session.scalars(select(ScheduleTeam.id).where(ScheduleTeam.name.in_(names))).all())
            if team_ids:
                session.execute(
                    delete(ScheduleGame).where(ScheduleGame.home_team_id.in_(team_ids) | ScheduleGame.away_team_id.in_(team_ids))
                )
                session.execute(delete(ConferenceStanding).where(ConferenceStanding.team_id.in_(team_ids)))
                session.execute(delete(ScheduleTeam).where(ScheduleTeam.id.in_(team_ids)))
            session.execute(delete(Club).where(Club.name.in_(names)))
            for key in (
                make_venue_key(SHARED, "Jacksonville", "FL"),
                make_venue_key(NAMED, "Bradenton", "FL"),
                make_venue_key(NAMED, "", ""),
                make_venue_key(SEVERAL, "", ""),
                make_venue_key("TBD", "", ""),
            ):
                row = session.get(VenueFieldPoint, key)
                if row is not None:
                    session.delete(row)
            session.commit()

    def _teams(self, session: Session) -> tuple[ScheduleTeam, ScheduleTeam, ScheduleTeam]:
        ecnl = ScheduleTeam(
            name=ECNL,
            age_group="U13",
            tier="ECNL",
            conference="Florida",
            city="Jacksonville",
            state="FL",
            gender="boys",
            source="athleteone",
        )
        home = ScheduleTeam(
            name=HOME,
            age_group="U13",
            tier="MLS-NEXT",
            conference="Florida",
            city="",
            state="",
            gender="boys",
            source="mls-assist",
            external_id=8907201,
        )
        away = ScheduleTeam(
            name=AWAY,
            age_group="U13",
            tier="MLS-NEXT",
            conference="Florida",
            city="",
            state="",
            gender="boys",
            source="mls-assist",
            external_id=8907202,
        )
        session.add_all([ecnl, home, away])
        session.flush()
        return ecnl, home, away

    def _game(self, session: Session, home: ScheduleTeam, away: ScheduleTeam, venue: str, *, source: str, city: str = "", state: str = "") -> ScheduleGame:
        game = ScheduleGame(
            home_team_id=home.id,
            away_team_id=away.id,
            starts_at=datetime(2026, 9, 1, 18, tzinfo=UTC),
            venue_name=venue,
            city=city,
            state=state,
            timezone="America/New_York",
            status="SCHEDULED",
            is_conference_game=True,
            competition_kind="conference",
            source=source,
        )
        session.add(game)
        session.flush()
        return game

    def _pin(self, session: Session, name: str, city: str, state: str, point: tuple[float, float], rule: str = "maps-result") -> None:
        latitude, longitude = point
        session.add(
            VenueFieldPoint(
                venue_key=make_venue_key(name, city, state),
                venue_name=name,
                city=city,
                state=state,
                status="found",
                latitude=latitude,
                longitude=longitude,
                geocode_kind="maps",
                pin_rule=rule,
                fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        session.flush()

    def test_shared_name_keeps_the_city_and_replaces_a_downtown_pin(self) -> None:
        with Session(engine) as session:
            ecnl, home, away = self._teams(session)
            self._game(session, ecnl, ecnl, SHARED, source="athleteone", city="Jacksonville", state="FL")
            mls = self._game(session, home, away, f"{SHARED} - Field 3", source="mls-assist")
            self._pin(session, SHARED, "Jacksonville", "FL", DOWNTOWN)
            session.commit()
            mls_id = mls.id

        hodges = _hit(SHARED, "Jacksonville", "FL", HODGES)
        calls: list[tuple] = []

        def known(name: str, city: str, state: str) -> FieldLookup:
            calls.append(("known", name, city, state))
            return FieldLookup(hodges, "accepted")

        def named(name: str) -> NamedFieldLookup:
            calls.append(("named", name))
            raise AssertionError(name)

        with Session(engine) as session:
            with patch("app.mls_venues.lookup_field_pin", side_effect=known), patch(
                "app.mls_venues.lookup_named_field", side_effect=named
            ):
                result = pass_mls_fields(session)
            session.commit()
            game = session.get(ScheduleGame, mls_id)
            pin = session.get(VenueFieldPoint, make_venue_key(SHARED, "Jacksonville", "FL"))
        assert game is not None and pin is not None
        self.assertEqual(game.city, "Jacksonville")
        self.assertEqual(game.state, "FL")
        self.assertEqual(result.copied, 1)
        self.assertEqual(result.replaced, 1)
        self.assertEqual(calls, [("known", SHARED, "Jacksonville", "FL")])
        self.assertEqual(pin.latitude, HODGES[0])
        self.assertEqual(pin.longitude, HODGES[1])
        self.assertEqual(pin.pin_rule, "name-state-city-v1")

    def test_a_pin_already_on_the_field_stays(self) -> None:
        with Session(engine) as session:
            ecnl, home, away = self._teams(session)
            self._game(session, ecnl, ecnl, SHARED, source="athleteone", city="Jacksonville", state="FL")
            self._game(session, home, away, SHARED, source="mls-assist")
            self._pin(session, SHARED, "Jacksonville", "FL", HODGES)
            session.commit()
            place_name = SHARED

        nearby = _hit(SHARED, "Jacksonville", "FL", (HODGES[0] + 0.001, HODGES[1]))
        with Session(engine) as session:
            with patch("app.mls_venues.lookup_field_pin", return_value=FieldLookup(nearby, "accepted")):
                result = pass_mls_fields(session)
            session.commit()
            pin = session.get(VenueFieldPoint, make_venue_key(place_name, "Jacksonville", "FL"))
        assert pin is not None
        self.assertEqual(result.kept, 1)
        self.assertEqual(result.replaced, 0)
        self.assertEqual(pin.latitude, HODGES[0])
        self.assertEqual(pin.longitude, HODGES[1])

    def test_rejected_check_drops_a_city_center_and_keeps_a_field(self) -> None:
        with Session(engine) as session:
            ecnl, home, away = self._teams(session)
            self._game(session, ecnl, ecnl, SHARED, source="athleteone", city="Jacksonville", state="FL")
            mls = self._game(session, home, away, SHARED, source="mls-assist")
            self._pin(session, SHARED, "Jacksonville", "FL", DOWNTOWN)
            session.commit()
            mls_id = mls.id

        with Session(engine) as session:
            with patch("app.mls_venues.lookup_field_pin", return_value=FieldLookup(None, "rejected")), patch(
                "app.mls_venues.geocode_city_point", return_value=DOWNTOWN
            ):
                result = pass_mls_fields(session)
            session.commit()
            game = session.get(ScheduleGame, mls_id)
            pin = session.get(VenueFieldPoint, make_venue_key(SHARED, "Jacksonville", "FL"))
        assert game is not None and pin is not None
        self.assertEqual(game.city, "Jacksonville")
        self.assertEqual(game.state, "FL")
        self.assertEqual(result.dropped_centroid, 1)
        self.assertIsNone(pin.latitude)
        self.assertIsNone(pin.longitude)

        with Session(engine) as session:
            pin = session.get(VenueFieldPoint, make_venue_key(SHARED, "Jacksonville", "FL"))
            assert pin is not None
            pin.latitude, pin.longitude = HODGES
            pin.status = "found"
            pin.pin_rule = "maps-result"
            session.commit()
        with Session(engine) as session:
            with patch("app.mls_venues.lookup_field_pin", return_value=FieldLookup(None, "rejected")), patch(
                "app.mls_venues.geocode_city_point", return_value=DOWNTOWN
            ):
                result = pass_mls_fields(session)
            session.commit()
            pin = session.get(VenueFieldPoint, make_venue_key(SHARED, "Jacksonville", "FL"))
        assert pin is not None
        self.assertEqual(result.dropped_centroid, 0)
        self.assertEqual(pin.latitude, HODGES[0])
        self.assertEqual(pin.longitude, HODGES[1])

    def test_a_hand_set_pin_is_not_moved(self) -> None:
        with Session(engine) as session:
            ecnl, home, away = self._teams(session)
            self._game(session, ecnl, ecnl, SHARED, source="athleteone", city="Jacksonville", state="FL")
            self._game(session, home, away, SHARED, source="mls-assist")
            self._pin(session, SHARED, "Jacksonville", "FL", DOWNTOWN, rule=PIN_RULE_MANUAL)
            session.commit()

        hodges = _hit(SHARED, "Jacksonville", "FL", HODGES)
        with Session(engine) as session:
            with patch("app.mls_venues.lookup_field_pin", return_value=FieldLookup(hodges, "accepted")):
                result = pass_mls_fields(session)
            session.commit()
            pin = session.get(VenueFieldPoint, make_venue_key(SHARED, "Jacksonville", "FL"))
        assert pin is not None
        self.assertEqual(pin.latitude, DOWNTOWN[0])
        self.assertEqual(pin.pin_rule, PIN_RULE_MANUAL)
        self.assertEqual(result.replaced, 0)

    def test_several_cities_stay_blank_and_an_unmatched_name_uses_the_park(self) -> None:
        with Session(engine) as session:
            ecnl, home, away = self._teams(session)
            self._game(session, ecnl, ecnl, SEVERAL, source="athleteone", city="Boise", state="ID")
            self._game(session, ecnl, ecnl, SEVERAL, source="athleteone", city="Frisco", state="TX")
            several = self._game(session, home, away, f"{SEVERAL} - Field 2", source="mls-assist")
            named = self._game(session, home, away, NAMED, source="mls-assist")
            blank = self._game(session, home, away, "TBD", source="mls-assist")
            session.commit()
            several_id, named_id, blank_id = several.id, named.id, blank.id

        calls: list[str] = []

        def known(name: str, city: str, state: str) -> FieldLookup:
            calls.append(name)
            raise AssertionError(name)

        def named_lookup(name: str) -> NamedFieldLookup:
            calls.append(name)
            self.assertEqual(name, NAMED)
            return NamedFieldLookup(_hit(name, "Bradenton", "FL", BRADENTON), "Bradenton", "FL", "accepted")

        with Session(engine) as session:
            with patch("app.mls_venues.lookup_field_pin", side_effect=known), patch(
                "app.mls_venues.lookup_named_field", side_effect=named_lookup
            ):
                result = pass_mls_fields(session)
            session.commit()
            several_game = session.get(ScheduleGame, several_id)
            named_game = session.get(ScheduleGame, named_id)
            blank_game = session.get(ScheduleGame, blank_id)
            pin = session.get(VenueFieldPoint, make_venue_key(NAMED, "Bradenton", "FL"))
        assert several_game is not None and named_game is not None and blank_game is not None and pin is not None
        self.assertEqual(several_game.city, "")
        self.assertEqual(several_game.state, "")
        self.assertEqual(blank_game.city, "")
        self.assertEqual(named_game.city, "Bradenton")
        self.assertEqual(named_game.state, "FL")
        self.assertEqual(pin.latitude, BRADENTON[0])
        self.assertEqual(calls, [NAMED])
        self.assertGreaterEqual(result.ambiguous, 1)
        self.assertEqual(result.named_accepted, 1)

    def test_schedule_refresh_copies_a_city_and_does_not_geocode_or_clear_it(self) -> None:
        payload = _payload()
        payload["competition_season"]["event_locations"][0]["name"] = "Probe Shared Refresh Field"
        with Session(engine) as session:
            ecnl = ScheduleTeam(
                name=ECNL,
                age_group="U13",
                tier="ECNL",
                conference="Florida",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add(ecnl)
            session.flush()
            away = ScheduleTeam(
                name=ECNL_2,
                age_group="U13",
                tier="ECNL",
                conference="Florida",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
            )
            session.add(away)
            session.flush()
            session.add(
                ScheduleGame(
                    home_team_id=ecnl.id,
                    away_team_id=away.id,
                    starts_at=datetime(2026, 8, 1, 18, tzinfo=UTC),
                    venue_name="Probe Shared Refresh Field",
                    city="Tampa",
                    state="FL",
                    timezone="America/New_York",
                    status="SCHEDULED",
                    is_conference_game=True,
                    competition_kind="conference",
                    source="athleteone",
                )
            )
            session.commit()

        def explode(*_args, **_kwargs):
            raise AssertionError("geocode")

        with patch("app.places._get", side_effect=explode), patch("app.mls_venues.lookup_field_pin", side_effect=explode), patch(
            "app.mls_venues.lookup_named_field", side_effect=explode
        ):
            upsert_parsed(parse_standings(payload, "MLS-NEXT"))
            with Session(engine) as session:
                game = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905001))
            assert game is not None
            self.assertEqual(game.city, "Tampa")
            self.assertEqual(game.state, "FL")
            upsert_parsed(parse_standings(payload, "MLS-NEXT"))
            with Session(engine) as session:
                game = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905001))
            assert game is not None
            self.assertEqual(game.city, "Tampa")
            self.assertEqual(game.state, "FL")
            payload["competition_season"]["events"].append(
                {
                    "id": 8905099,
                    "competition_id": 1605,
                    "home_squad_id": 8903747,
                    "away_squad_id": 8903748,
                    "home_organisation_id": 8903612,
                    "away_organisation_id": 8903613,
                    "home_squad_name": "U19",
                    "away_squad_name": "U19",
                    "event_location_id": 1,
                    "start_time": "2026-10-01T18:00:00Z",
                    "local_timezone": "America/New_York",
                    "completed": False,
                }
            )
            upsert_parsed(parse_standings(payload, "MLS-NEXT"))
        with Session(engine) as session:
            fresh = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905099))
            kept = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905001))
        assert fresh is not None and kept is not None
        self.assertEqual(fresh.city, "Tampa")
        self.assertEqual(fresh.state, "FL")
        self.assertEqual(kept.city, "Tampa")
        self.assertEqual(kept.state, "FL")


if __name__ == "__main__":
    unittest.main()
