"""Field-gap lists, and the blank-city location save.

A read does not write. Saving city and state updates those two columns on the
MLS games in that location group.
"""

from __future__ import annotations

import os
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.database import engine
from app.field_gaps import PAGE_SIZE, collect_page, location_name
from app.locations import make_venue_key
from app.main import app
from app.models import Base, ScheduleGame, ScheduleTeam, VenueFieldPoint
from sqlmodel import SQLModel

SECRET = "probe-gap-secret"
_PAGE_PARAMS = {
    "blank_city_locations": "blank_page",
    "unpinned_complexes": "complex_page",
    "tbd_games": "tbd_page",
}


HOME = "Probe Gap Home"
AWAY = "Probe Gap Away"
ECNL_HOME = "Probe Gap ECNL Home"
ECNL_AWAY = "Probe Gap ECNL Away"


def _sign_in(client: TestClient, subject: str, email: str) -> str:
    os.environ["AUTH_INTERNAL_SECRET"] = SECRET
    opened = client.post(
        "/auth/session",
        headers={"X-Internal-Auth": SECRET},
        json={
            "provider": "google",
            "subject": subject,
            "email": email,
            "email_verified": True,
            "display_name": "Probe Gap",
            "client": "web",
        },
    )
    assert opened.status_code == 200, opened.text
    return opened.json()["token"]


class FieldGapTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        SQLModel.metadata.create_all(engine)
        os.environ["AUTH_INTERNAL_SECRET"] = SECRET
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with engine.begin() as connection:
            if connection.execute(text("SELECT to_regclass('public.game')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM game
                        WHERE home_team_id IN (SELECT id FROM team WHERE name LIKE 'Probe Gap %')
                           OR away_team_id IN (SELECT id FROM team WHERE name LIKE 'Probe Gap %')
                        """
                    )
                )
            if connection.execute(text("SELECT to_regclass('public.venue_field_point')")).scalar() is not None:
                connection.execute(text("DELETE FROM venue_field_point WHERE venue_name LIKE 'Probe Gap %'"))
            if connection.execute(text("SELECT to_regclass('public.venue_name_correction')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM venue_name_correction
                        WHERE name_key LIKE 'probe gap %' OR complex_name LIKE 'Probe Gap %'
                        """
                    )
                )
            if connection.execute(text("SELECT to_regclass('public.team')")).scalar() is not None:
                connection.execute(text("DELETE FROM team WHERE name LIKE 'Probe Gap %'"))
            if connection.execute(text("SELECT to_regclass('public.auth_identity')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM app_user
                        WHERE id IN (
                            SELECT user_id FROM auth_identity WHERE provider_subject LIKE 'probe-gap-%'
                        )
                        """
                    )
                )

    def _teams(self, session: Session) -> tuple[ScheduleTeam, ScheduleTeam, ScheduleTeam, ScheduleTeam]:
        mls_home = ScheduleTeam(
            name=HOME,
            age_group="U13",
            tier="MLS-NEXT",
            conference="Probe Gap",
            city="Tampa",
            state="FL",
            gender="boys",
            source="mls-assist",
        )
        mls_away = ScheduleTeam(
            name=AWAY,
            age_group="U13",
            tier="MLS-NEXT",
            conference="Probe Gap",
            city="Tampa",
            state="FL",
            gender="boys",
            source="mls-assist",
        )
        ecnl_home = ScheduleTeam(
            name=ECNL_HOME,
            age_group="U14",
            tier="ECNL",
            conference="Probe Gap",
            city="Tampa",
            state="FL",
            gender="boys",
            source="athleteone",
        )
        ecnl_away = ScheduleTeam(
            name=ECNL_AWAY,
            age_group="U14",
            tier="ECNL",
            conference="Probe Gap",
            city="Tampa",
            state="FL",
            gender="boys",
            source="athleteone",
        )
        session.add_all([mls_home, mls_away, ecnl_home, ecnl_away])
        session.flush()
        return mls_home, mls_away, ecnl_home, ecnl_away

    def _game(
        self,
        session: Session,
        home: ScheduleTeam,
        away: ScheduleTeam,
        venue: str,
        *,
        source: str,
        city: str = "",
        state: str = "",
        kickoff: datetime,
        field_name: str | None = None,
    ) -> ScheduleGame:
        game = ScheduleGame(
            home_team_id=home.id,
            away_team_id=away.id,
            starts_at=kickoff,
            venue_name=venue,
            city=city,
            state=state,
            timezone="America/New_York",
            status="SCHEDULED",
            is_conference_game=True,
            competition_kind="conference",
            source=source,
            field_name=field_name,
        )
        session.add(game)
        session.flush()
        return game

    def _pin(self, session: Session, name: str, city: str, state: str, status: str) -> None:
        session.add(
            VenueFieldPoint(
                venue_key=make_venue_key(name, city, state),
                venue_name=name,
                city=city,
                state=state,
                status=status,
                fetched_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
        )
        session.flush()

    def _rows(self, session: Session) -> list[tuple]:
        return list(
            session.execute(
                select(
                    ScheduleGame.id,
                    ScheduleGame.venue_name,
                    ScheduleGame.city,
                    ScheduleGame.state,
                    ScheduleGame.field_name,
                )
                .join(ScheduleTeam, ScheduleTeam.id == ScheduleGame.home_team_id)
                .where(ScheduleTeam.name.like("Probe Gap %"))
            ).all()
        )

    def _gaps(self, client: TestClient, headers: dict[str, str], **pages: int) -> dict:
        params = {
            "blank_page": str(pages.get("blank_page", 1)),
            "complex_page": str(pages.get("complex_page", 1)),
            "tbd_page": str(pages.get("tbd_page", 1)),
        }
        response = client.get("/admin/field-gaps", headers=headers, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("no-store", response.headers.get("cache-control", ""))
        body = response.json()
        self.assertEqual(body["page_size"], PAGE_SIZE)
        self.assertLess(len(response.content), 512 * 1024)
        for key in _PAGE_PARAMS:
            block = body[key]
            self.assertIsInstance(block["rows"], list)
            self.assertLessEqual(len(block["rows"]), PAGE_SIZE)
            self.assertGreaterEqual(int(block["total"]), len(block["rows"]))
            self.assertGreaterEqual(int(block["page"]), 1)
        return body

    def _ordered_games(
        self,
        client: TestClient,
        headers: dict[str, str],
        key: str,
        wanted: list[int],
        absent: set[int],
    ) -> list[dict]:
        found: list[dict] = []
        seen: set[int] = set()
        wanted_set = set(wanted)
        page = 1
        covered = 0
        param = _PAGE_PARAMS[key]
        while page <= 500:
            body = self._gaps(client, headers, **{param: page})
            block = body[key]
            self.assertEqual(int(block["page"]), page)
            for row in block["rows"]:
                row_id = int(row["id"])
                self.assertNotIn(row_id, absent)
                if row_id in wanted_set:
                    found.append(row)
                    seen.add(row_id)
            covered += len(block["rows"])
            if seen == wanted_set or covered >= int(block["total"]) or not block["rows"]:
                break
            page += 1
        self.assertEqual([int(row["id"]) for row in found], wanted)
        return found

    def _probe_rows(self, client: TestClient, headers: dict[str, str], key: str) -> list[dict]:
        found: list[dict] = []
        page = 1
        covered = 0
        param = _PAGE_PARAMS[key]
        while page <= 500:
            body = self._gaps(client, headers, **{param: page})
            block = body[key]
            self.assertEqual(int(block["page"]), page)
            for row in block["rows"]:
                name = str(row["name"])
                if name.casefold().startswith("probe gap"):
                    found.append(row)
            covered += len(block["rows"])
            if covered >= int(block["total"]) or not block["rows"]:
                break
            page += 1
        return found

    def test_lists_follow_the_database(self) -> None:
        kick = datetime(2026, 9, 1, 18, tzinfo=UTC)
        later = datetime(2026, 9, 2, 18, tzinfo=UTC)
        with Session(engine) as session:
            mls_home, mls_away, ecnl_home, ecnl_away = self._teams(session)
            blank = self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Blank",
                source="mls-assist",
                kickoff=kick,
                field_name="Keep Me",
            )
            spaces = self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Spaces",
                source="mls-assist",
                city="   ",
                state="  ",
                kickoff=later,
            )
            nbsp = self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Nbsp",
                source="mls-assist",
                city="\xa0",
                kickoff=datetime(2026, 9, 3, 18, tzinfo=UTC),
            )
            mls_tbd = self._game(session, mls_home, mls_away, "TBD", source="mls-assist", kickoff=kick)
            numbered = self._game(
                session,
                mls_home,
                mls_away,
                "TBD - Field 2",
                source="mls-assist",
                kickoff=later,
            )
            self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Park - Field 1",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
            )
            self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Park - Field 2",
                source="mls-assist",
                city="tampa",
                state="fl",
                kickoff=later,
            )
            self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Pinned",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
            )
            self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Miss",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
            )
            annex = self._game(
                session,
                mls_home,
                mls_away,
                "Probe Gap Stadium TBD Annex",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
            )
            ecnl_blank = self._game(
                session,
                ecnl_home,
                ecnl_away,
                "Probe Gap ECNL",
                source="athleteone",
                kickoff=kick,
            )
            ecnl_tbd = self._game(session, ecnl_home, ecnl_away, "TBD", source="athleteone", kickoff=datetime(2026, 8, 1, 15, tzinfo=UTC))
            self._pin(session, "Probe Gap Pinned", "Tampa", "FL", "found")
            self._pin(session, "Probe Gap Miss", "Tampa", "FL", "miss")
            session.commit()
            mls_home_id = int(mls_home.id)
            mls_away_id = int(mls_away.id)
            blank_id = int(blank.id)
            mls_tbd_id = int(mls_tbd.id)
            numbered_id = int(numbered.id)
            annex_id = int(annex.id)
            ecnl_blank_id = int(ecnl_blank.id)
            ecnl_tbd_id = int(ecnl_tbd.id)
            before_rows = {tuple(row) for row in self._rows(session)}
            before_pins = session.scalar(select(func.count()).select_from(VenueFieldPoint))

        with TestClient(app) as client:
            self.assertEqual(client.get("/admin/field-gaps").status_code, 401)
            stranger = _sign_in(client, "probe-gap-stranger", "someone@example.com")
            self.assertEqual(client.get("/admin/field-gaps", headers={"Authorization": f"Bearer {stranger}"}).status_code, 403)
            denied = {"location": "Probe Gap Blank", "city": "Tampa", "state": "FL"}
            self.assertEqual(client.post("/admin/field-gaps", json=denied).status_code, 401)
            self.assertEqual(
                client.post("/admin/field-gaps", headers={"Authorization": f"Bearer {stranger}"}, json=denied).status_code,
                403,
            )

            token = _sign_in(client, "probe-gap-admin", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                blank_rows = self._probe_rows(client, headers, "blank_city_locations")
                self.assertEqual(
                    [(row["name"], row["game_count"], row["state"]) for row in blank_rows],
                    [("Probe Gap Blank", 1, ""), ("Probe Gap Nbsp", 1, ""), ("Probe Gap Spaces", 1, "")],
                )
                self.assertNotIn("Probe Gap ECNL", [row["name"] for row in blank_rows])
                self.assertEqual(set(blank_rows[0]), {"name", "game_count", "state"})

                complexes = {row["name"]: row for row in self._probe_rows(client, headers, "unpinned_complexes")}
                self.assertEqual(set(complexes), {"Probe Gap Park", "Probe Gap Stadium TBD Annex"})
                self.assertEqual(complexes["Probe Gap Park"]["city"], "Tampa")
                self.assertEqual(complexes["Probe Gap Park"]["state"], "FL")
                self.assertEqual(complexes["Probe Gap Park"]["game_count"], 2)
                self.assertEqual(complexes["Probe Gap Park"]["venue_key"], make_venue_key("Probe Gap Park", "Tampa", "FL"))
                self.assertEqual(complexes["Probe Gap Stadium TBD Annex"]["game_count"], 1)
                self.assertNotIn("Probe Gap Pinned", complexes)
                self.assertNotIn("Probe Gap Miss", complexes)

                tbd_rows = self._ordered_games(
                    client,
                    headers,
                    "tbd_games",
                    [ecnl_tbd_id, mls_tbd_id, numbered_id],
                    {annex_id, blank_id, ecnl_blank_id},
                )
                numbered_row = next(row for row in tbd_rows if row["id"] == numbered_id)
                self.assertEqual(numbered_row["name"], "TBD - Field 2")

            with Session(engine) as session:
                added = self._game(
                    session,
                    session.get(ScheduleTeam, mls_home_id),
                    session.get(ScheduleTeam, mls_away_id),
                    "Probe Gap Later",
                    source="mls-assist",
                    kickoff=datetime(2026, 9, 4, 18, tzinfo=UTC),
                )
                session.commit()
                added_id = int(added.id)

            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                second_blank = self._probe_rows(client, headers, "blank_city_locations")
            self.assertNotIn("Probe Gap Later", [row["name"] for row in blank_rows])
            self.assertEqual(
                [row["name"] for row in second_blank],
                ["Probe Gap Blank", "Probe Gap Later", "Probe Gap Nbsp", "Probe Gap Spaces"],
            )

        with Session(engine) as session:
            after_rows = {tuple(row) for row in self._rows(session) if row.id != added_id}
            self.assertEqual(before_rows, after_rows)
            self.assertEqual(before_pins, session.scalar(select(func.count()).select_from(VenueFieldPoint)))
            kept = session.get(ScheduleGame, blank_id)
            assert kept is not None
            self.assertEqual(kept.venue_name, "Probe Gap Blank")
            self.assertEqual(kept.city, "")
            self.assertEqual(kept.field_name, "Keep Me")
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Gap Park", "Tampa", "FL")))

    def test_manual_pin_drops_the_complex_on_the_next_read(self) -> None:
        kick = datetime(2026, 9, 5, 18, tzinfo=UTC)
        with Session(engine) as session:
            home, away, _ecnl_home, _ecnl_away = self._teams(session)
            game = self._game(
                session,
                home,
                away,
                "Probe Gap Hand Park - Field 1",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
                field_name="Keep Me",
            )
            session.commit()
            game_id = int(game.id)

        with TestClient(app) as client:
            token = _sign_in(client, "probe-gap-hand", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                listed = self._probe_rows(client, headers, "unpinned_complexes")
            row = next(item for item in listed if item["name"] == "Probe Gap Hand Park")
            key = make_venue_key("Probe Gap Hand Park", "Tampa", "FL")
            self.assertEqual(row["venue_key"], key)
            saved = client.post(
                "/admin/field-pins",
                headers=headers,
                json={
                    "venue_key": row["venue_key"],
                    "latitude": "30.09074022710416",
                    "longitude": "-81.56896571349351",
                    "venue_name": row["name"],
                    "city": row["city"],
                    "state": row["state"],
                },
            )
            self.assertEqual(saved.status_code, 200, saved.text)
            self.assertEqual(saved.json()["pin_rule"], "manual")
            self.assertEqual(saved.json()["latitude"], 30.09074022710416)
            self.assertEqual(saved.json()["longitude"], -81.56896571349351)
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                again = self._probe_rows(client, headers, "unpinned_complexes")
            self.assertNotIn("Probe Gap Hand Park", [item["name"] for item in again])

        with Session(engine) as session:
            kept = session.get(ScheduleGame, game_id)
            pin = session.get(VenueFieldPoint, key)
            assert kept is not None and pin is not None
            self.assertEqual(kept.venue_name, "Probe Gap Hand Park - Field 1")
            self.assertEqual(kept.city, "Tampa")
            self.assertEqual(kept.state, "FL")
            self.assertEqual(kept.field_name, "Keep Me")
            self.assertEqual(pin.pin_rule, "manual")
            self.assertEqual(pin.latitude, 30.09074022710416)
            self.assertEqual(pin.longitude, -81.56896571349351)

    def test_each_response_is_one_page(self) -> None:
        kick = datetime(2026, 10, 1, 12, tzinfo=UTC)
        added = PAGE_SIZE + 10
        with Session(engine) as session:
            home, away, _ecnl_home, _ecnl_away = self._teams(session)
            for index in range(added):
                moment = kick.replace(minute=index)
                self._game(session, home, away, f"Probe Gap Bound Blank {index:02d}", source="mls-assist", kickoff=moment)
                self._game(session, home, away, f"TBD - Field {index}", source="mls-assist", kickoff=moment)
                self._game(
                    session,
                    home,
                    away,
                    f"Probe Gap Bound Complex {index:02d} - Field 1",
                    source="mls-assist",
                    city="Tampa",
                    state="FL",
                    kickoff=moment,
                )
            self._game(
                session,
                home,
                away,
                "Probe Gap Bound Blank 00 - Field 2",
                source="mls-assist",
                kickoff=kick,
            )
            session.commit()

        with TestClient(app) as client:
            token = _sign_in(client, "probe-gap-page", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                body = self._gaps(client, headers)
                second = self._gaps(client, headers, blank_page=2, complex_page=2, tbd_page=2)
                blank_rows = self._probe_rows(client, headers, "blank_city_locations")
        self.assertEqual(set(body["blank_city_locations"]["rows"][0]), {"name", "game_count", "state"})
        merged = next(row for row in blank_rows if row["name"] == "Probe Gap Bound Blank 00")
        self.assertEqual(merged["game_count"], 2)
        self.assertNotIn("Probe Gap Bound Blank 00 - Field 2", [row["name"] for row in blank_rows])
        for key in ("blank_city_locations", "unpinned_complexes", "tbd_games"):
            block = body[key]
            self.assertGreaterEqual(block["total"], added)
            self.assertEqual(block["page"], 1)
            self.assertLessEqual(len(block["rows"]), PAGE_SIZE)
            self.assertLess(len(block["rows"]), block["total"])
            self.assertEqual(second[key]["page"], 2)
            self.assertGreater(len(second[key]["rows"]), 0)
            self.assertLessEqual(len(second[key]["rows"]), PAGE_SIZE)
            first_ids = [row.get("id", row.get("venue_key", row.get("name"))) for row in block["rows"]]
            second_ids = [row.get("id", row.get("venue_key", row.get("name"))) for row in second[key]["rows"]]
            self.assertTrue(set(first_ids).isdisjoint(second_ids))


    def test_save_writes_city_and_state_on_the_location_group(self) -> None:
        kick = datetime(2026, 9, 6, 18, tzinfo=UTC)
        with Session(engine) as session:
            home, away, ecnl_home, ecnl_away = self._teams(session)
            field_two = self._game(
                session,
                home,
                away,
                "Probe Gap Complex - Field 2",
                source="mls-assist",
                state="ga",
                kickoff=kick,
            )
            field_two.home_score = 2
            field_two.away_score = 1
            field_two.home_penalty_score = 5
            field_two.away_penalty_score = 4
            field_two.venue_lat = 1.25
            field_two.field_surface = "Turf"
            field_one = self._game(
                session,
                home,
                away,
                "Probe Gap Complex - Field 1",
                source="mls-assist",
                city="\xa0",
                state="GA",
                kickoff=kick,
            )
            bare = self._game(
                session,
                home,
                away,
                "Probe Gap Complex",
                source="mls-assist",
                state="GA",
                kickoff=kick,
                field_name="4",
            )
            lower = self._game(
                session,
                home,
                away,
                "probe gap complex - Field 3",
                source="mls-assist",
                city="   ",
                state="ga",
                kickoff=kick,
            )
            filled = self._game(
                session,
                home,
                away,
                "Probe Gap Complex",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
                field_name="Keep",
            )
            ecnl = self._game(
                session,
                ecnl_home,
                ecnl_away,
                "Probe Gap Complex - Field 2",
                source="athleteone",
                kickoff=kick,
            )
            station = self._game(session, home, away, "Probe Gap Station - 12", source="mls-assist", kickoff=kick)
            station_bare = self._game(session, home, away, "Probe Gap Station", source="mls-assist", kickoff=kick)
            academy = self._game(session, home, away, "Probe Gap Academy Field - 11", source="mls-assist", kickoff=kick)
            academy_stored = self._game(
                session,
                home,
                away,
                "Probe Gap Academy Field",
                source="mls-assist",
                kickoff=kick,
                field_name="11",
            )
            ground = self._game(session, home, away, "Probe Gap Training Ground - 5", source="mls-assist", kickoff=kick)
            ground_bare = self._game(session, home, away, "Probe Gap Training Ground", source="mls-assist", kickoff=kick)
            opened = self._game(session, home, away, "Probe Gap Open - Field 1", source="mls-assist", kickoff=kick)
            self._pin(session, "Probe Gap Complex", "Tampa", "FL", "miss")
            miss = session.get(VenueFieldPoint, make_venue_key("Probe Gap Complex", "Tampa", "FL"))
            assert miss is not None
            miss.pin_rule = "miss"
            session.commit()
            ids = {
                "field_two": int(field_two.id),
                "field_one": int(field_one.id),
                "bare": int(bare.id),
                "lower": int(lower.id),
                "filled": int(filled.id),
                "ecnl": int(ecnl.id),
                "station": int(station.id),
                "station_bare": int(station_bare.id),
                "academy": int(academy.id),
                "academy_stored": int(academy_stored.id),
                "ground": int(ground.id),
                "ground_bare": int(ground_bare.id),
                "opened": int(opened.id),
            }
            pin_key = make_venue_key("Probe Gap Complex", "Tampa", "FL")

        def stored(session: Session, game_id: int) -> tuple:
            game = session.get(ScheduleGame, game_id)
            assert game is not None
            return (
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
                game.source,
            )

        with TestClient(app) as client:
            token = _sign_in(client, "probe-gap-save", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                listed = {row["name"]: row for row in self._probe_rows(client, headers, "blank_city_locations")}
                self.assertEqual(listed["Probe Gap Complex"]["game_count"], 4)
                self.assertEqual(listed["Probe Gap Complex"]["state"], "GA")
                self.assertNotIn("probe gap complex", listed)
                self.assertEqual(listed["Probe Gap Academy Field"]["game_count"], 2)
                self.assertEqual(listed["Probe Gap Station - 12"]["game_count"], 1)
                self.assertEqual(listed["Probe Gap Station"]["game_count"], 1)
                self.assertEqual(listed["Probe Gap Training Ground - 5"]["game_count"], 1)
                self.assertEqual(listed["Probe Gap Training Ground"]["game_count"], 1)
                self.assertNotIn("id", listed["Probe Gap Complex"])

                empty = client.post(
                    "/admin/field-gaps",
                    headers=headers,
                    json={"location": "Probe Gap Complex", "city": "  ", "state": ""},
                )
                self.assertEqual(empty.status_code, 200, empty.text)
                self.assertEqual(empty.json()["updated"], 0)

                rejected = client.post(
                    "/admin/field-gaps",
                    headers=headers,
                    json={"location": "Probe Gap Complex", "city": "tampa", "state": "Florida"},
                )
                self.assertEqual(rejected.status_code, 400, rejected.text)
                too_long = client.post(
                    "/admin/field-gaps",
                    headers=headers,
                    json={"location": "Probe Gap Complex", "city": "T" * 81, "state": "FL"},
                )
                self.assertEqual(too_long.status_code, 400, too_long.text)

                saved = client.post(
                    "/admin/field-gaps",
                    headers=headers,
                    json={"location": "Probe Gap Complex - Field 2", "city": "  tampa  ", "state": "fl"},
                )
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(saved.json()["updated"], 4)

                state_only = client.post(
                    "/admin/field-gaps",
                    headers=headers,
                    json={"location": "Probe Gap Station - 12", "city": "", "state": "nc"},
                )
                self.assertEqual(state_only.status_code, 200, state_only.text)
                self.assertEqual(state_only.json()["updated"], 1)

                opened_save = client.post(
                    "/admin/field-gaps",
                    headers=headers,
                    json={"location": "Probe Gap Open", "city": "Orlando", "state": "FL"},
                )
                self.assertEqual(opened_save.status_code, 200, opened_save.text)
                self.assertEqual(opened_save.json()["updated"], 1)

                again = self._probe_rows(client, headers, "blank_city_locations")
                again_names = {row["name"]: row for row in again}
                self.assertNotIn("Probe Gap Complex", again_names)
                self.assertNotIn("Probe Gap Open", again_names)
                self.assertEqual(again_names["Probe Gap Station - 12"]["state"], "NC")
                self.assertEqual(again_names["Probe Gap Station"]["state"], "")
                complexes = {row["name"]: row for row in self._probe_rows(client, headers, "unpinned_complexes")}
                self.assertNotIn("Probe Gap Complex", complexes)
                self.assertEqual(complexes["Probe Gap Open"]["city"], "Orlando")
                self.assertEqual(complexes["Probe Gap Open"]["state"], "FL")
                self.assertEqual(complexes["Probe Gap Open"]["game_count"], 1)

        with Session(engine) as session:
            field_two_row = stored(session, ids["field_two"])
            self.assertEqual(
                field_two_row,
                ("Probe Gap Complex - Field 2", None, "tampa", "FL", 2, 1, 5, 4, 1.25, "Turf", "mls-assist"),
            )
            self.assertEqual(stored(session, ids["field_one"])[:4], ("Probe Gap Complex - Field 1", None, "tampa", "FL"))
            self.assertEqual(stored(session, ids["bare"])[:4], ("Probe Gap Complex", "4", "tampa", "FL"))
            self.assertEqual(stored(session, ids["lower"])[:4], ("probe gap complex - Field 3", None, "tampa", "FL"))
            self.assertEqual(stored(session, ids["filled"])[:4], ("Probe Gap Complex", "Keep", "Tampa", "FL"))
            self.assertEqual(stored(session, ids["ecnl"])[2:4], ("", ""))
            self.assertEqual(stored(session, ids["ecnl"])[-1], "athleteone")
            self.assertEqual(stored(session, ids["station"])[2:4], ("", "NC"))
            self.assertEqual(stored(session, ids["station"])[0], "Probe Gap Station - 12")
            self.assertEqual(stored(session, ids["station_bare"])[2:4], ("", ""))
            self.assertEqual(stored(session, ids["ground"])[0], "Probe Gap Training Ground - 5")
            self.assertEqual(stored(session, ids["ground"])[2], "")
            self.assertEqual(stored(session, ids["ground_bare"])[0], "Probe Gap Training Ground")
            self.assertEqual(stored(session, ids["academy"])[0], "Probe Gap Academy Field - 11")
            self.assertEqual(stored(session, ids["academy_stored"])[:2], ("Probe Gap Academy Field", "11"))
            opened_row = stored(session, ids["opened"])
            self.assertEqual(opened_row[0], "Probe Gap Open - Field 1")
            self.assertEqual(opened_row[1], None)
            self.assertEqual(opened_row[2:4], ("Orlando", "FL"))
            pin = session.get(VenueFieldPoint, pin_key)
            assert pin is not None
            self.assertEqual(pin.status, "miss")
            self.assertEqual(pin.pin_rule, "miss")
            self.assertIsNone(pin.latitude)
            self.assertIsNone(pin.longitude)
            self.assertIsNone(session.get(VenueFieldPoint, make_venue_key("Probe Gap Open", "Orlando", "FL")))


    def test_place_lists_put_the_most_games_first(self) -> None:
        kick = datetime(2026, 11, 2, 18, tzinfo=UTC)
        with Session(engine) as session:
            home, away, _ecnl_home, _ecnl_away = self._teams(session)
            for _index in range(3):
                self._game(session, home, away, "Probe Gap Zebra", source="mls-assist", kickoff=kick)
            self._game(session, home, away, "Probe Gap Alpha", source="mls-assist", kickoff=kick)
            for _index in range(4):
                self._game(
                    session,
                    home,
                    away,
                    "Probe Gap Packed",
                    source="mls-assist",
                    city="Tampa",
                    state="FL",
                    kickoff=kick,
                )
            self._game(
                session,
                home,
                away,
                "Probe Gap Middle",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
            )
            session.commit()

        with TestClient(app) as client:
            token = _sign_in(client, "probe-gap-order", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            blank_rows = self._probe_rows(client, headers, "blank_city_locations")
            complex_rows = self._probe_rows(client, headers, "unpinned_complexes")
        blank = [row["name"] for row in blank_rows]
        complexes = [row["name"] for row in complex_rows]
        self.assertLess(blank.index("Probe Gap Zebra"), blank.index("Probe Gap Alpha"))
        self.assertLess(complexes.index("Probe Gap Packed"), complexes.index("Probe Gap Middle"))
        self.assertGreater(next(row["game_count"] for row in blank_rows if row["name"] == "Probe Gap Zebra"), 1)
        counts = [row["game_count"] for row in blank_rows]
        self.assertEqual(counts, sorted(counts, reverse=True))
        complex_counts = [row["game_count"] for row in complex_rows]
        self.assertEqual(complex_counts, sorted(complex_counts, reverse=True))

    def test_blank_city_pin_leaves_the_games_alone(self) -> None:
        kick = datetime(2026, 11, 3, 18, tzinfo=UTC)
        with Session(engine) as session:
            home, away, ecnl_home, ecnl_away = self._teams(session)
            georgia = self._game(session, home, away, "Probe Gap Pin Lot - Field 2", source="mls-assist", state="GA", kickoff=kick)
            florida = self._game(session, home, away, "Probe Gap Pin Lot", source="mls-assist", state="FL", kickoff=kick, field_name="Keep Me")
            ecnl = self._game(session, ecnl_home, ecnl_away, "Probe Gap Pin Lot", source="athleteone", kickoff=kick)
            session.commit()
            ids = (int(georgia.id), int(florida.id), int(ecnl.id))
            before = [self._snapshot(session, game_id) for game_id in ids]

        with TestClient(app) as client:
            stranger = _sign_in(client, "probe-gap-pin-stranger", "someone@example.com")
            denied = {"location": "Probe Gap Pin Lot", "latitude": "30.1", "longitude": "-81.5"}
            self.assertEqual(client.post("/admin/field-gaps/pin", json=denied).status_code, 401)
            self.assertEqual(
                client.post("/admin/field-gaps/pin", headers={"Authorization": f"Bearer {stranger}"}, json=denied).status_code,
                403,
            )
            token = _sign_in(client, "probe-gap-pin", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            teams_before = client.get("/teams", params={"league": "mls-next", "q": "Probe Gap"}).json()
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.places.lookup_field_pin", side_effect=AssertionError("lookup")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                missing = client.post(
                    "/admin/field-gaps/pin",
                    headers=headers,
                    json={"location": "Probe Gap Missing Lot", "latitude": "30.1", "longitude": "-81.5"},
                )
                self.assertEqual(missing.status_code, 404, missing.text)
                saved = client.post(
                    "/admin/field-gaps/pin",
                    headers=headers,
                    json={"location": "Probe Gap Pin Lot - Field 2", "latitude": "30.09074022710416", "longitude": "-81.56896571349351"},
                )
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(saved.json()["saved"], 2)
                listed = {row["name"] for row in self._probe_rows(client, headers, "blank_city_locations")}
                self.assertIn("Probe Gap Pin Lot", listed)
            teams_after = client.get("/teams", params={"league": "mls-next", "q": "Probe Gap"}).json()
            self.assertEqual(teams_before, teams_after)

        with Session(engine) as session:
            after = [self._snapshot(session, game_id) for game_id in ids]
            self.assertEqual(before, after)
            for state in ("GA", "FL"):
                pin = session.get(VenueFieldPoint, make_venue_key("Probe Gap Pin Lot", "", state))
                assert pin is not None
                self.assertEqual(pin.status, "found")
                self.assertEqual(pin.geocode_kind, "manual")
                self.assertEqual(pin.pin_rule, "manual")
                self.assertEqual(pin.city, "")
                self.assertEqual(pin.state, state)
                self.assertEqual(pin.latitude, 30.09074022710416)
                self.assertEqual(pin.longitude, -81.56896571349351)
                self.assertIsNone(pin.provider)
                self.assertIsNone(pin.formatted_address)

    def test_merge_rewrites_the_complex_name_and_keeps_the_rest(self) -> None:
        kick = datetime(2026, 11, 4, 18, tzinfo=UTC)
        with Session(engine) as session:
            home, away, ecnl_home, ecnl_away = self._teams(session)
            numbered = self._game(session, home, away, "Probe Gap Station - 12", source="mls-assist", state="GA", kickoff=kick)
            numbered.home_score = 3
            numbered.away_score = 1
            numbered.field_surface = "Turf"
            bare = self._game(session, home, away, "Probe Gap Station", source="mls-assist", kickoff=kick)
            kept = self._game(
                session,
                home,
                away,
                "Probe Gap Keep - Field 2",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
                field_name="Keep Me",
            )
            kept.venue_lat = 1.5
            opened = self._game(
                session,
                home,
                away,
                "Probe Gap Open - Field 1",
                source="mls-assist",
                city="Orlando",
                state="FL",
                kickoff=kick,
            )
            ecnl = self._game(session, ecnl_home, ecnl_away, "Probe Gap Station - 12", source="athleteone", kickoff=kick)
            pinned = self._game(
                session,
                home,
                away,
                "Probe Gap Already Pinned",
                source="mls-assist",
                city="Tampa",
                state="FL",
                kickoff=kick,
            )
            self._pin(session, "Probe Gap Already Pinned", "Tampa", "FL", "found")
            session.commit()
            ids = {
                "numbered": int(numbered.id),
                "bare": int(bare.id),
                "kept": int(kept.id),
                "opened": int(opened.id),
                "ecnl": int(ecnl.id),
                "pinned": int(pinned.id),
            }
            before = {key: self._snapshot(session, game_id) for key, game_id in ids.items()}

        with TestClient(app) as client:
            token = _sign_in(client, "probe-gap-merge", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            teams_before = client.get("/teams", params={"league": "mls-next", "q": "Probe Gap"}).json()
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.places.lookup_field_pin", side_effect=AssertionError("lookup")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                rejected = client.post(
                    "/admin/field-gaps/merge",
                    headers=headers,
                    json={"locations": ["Probe Gap Station - 12"], "complex_name": "TBD"},
                )
                self.assertEqual(rejected.status_code, 400, rejected.text)
                skipped = client.post(
                    "/admin/field-gaps/merge",
                    headers=headers,
                    json={
                        "venue_keys": [make_venue_key("Probe Gap Already Pinned", "Tampa", "FL")],
                        "complex_name": "Probe Gap Already Pinned",
                    },
                )
                self.assertEqual(skipped.status_code, 200, skipped.text)
                self.assertEqual(skipped.json()["matched"], 0)
                saved = client.post(
                    "/admin/field-gaps/merge",
                    headers=headers,
                    json={
                        "locations": ["Probe Gap Station - 12", "Probe Gap Station"],
                        "venue_keys": [make_venue_key("Probe Gap Open - Field 1", "Orlando", "FL"), make_venue_key("Probe Gap Keep", "Tampa", "FL")],
                        "complex_name": "Probe Gap Station - 12",
                    },
                )
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(saved.json()["complex_name"], "Probe Gap Station")
                self.assertEqual(saved.json()["matched"], 4)
                self.assertEqual(saved.json()["updated"], 3)
                blank = {row["name"]: row for row in self._probe_rows(client, headers, "blank_city_locations")}
                self.assertNotIn("Probe Gap Station - 12", blank)
                self.assertEqual(blank["Probe Gap Station"]["game_count"], 2)
                complex_rows = self._probe_rows(client, headers, "unpinned_complexes")
                complex_names = {row["name"] for row in complex_rows}
                self.assertNotIn("Probe Gap Open", complex_names)
                self.assertNotIn("Probe Gap Keep", complex_names)
                station_cities = {row["city"] for row in complex_rows if row["name"] == "Probe Gap Station"}
                self.assertEqual(station_cities, {"Orlando", "Tampa"})
            teams_after = client.get("/teams", params={"league": "mls-next", "q": "Probe Gap"}).json()
            self.assertEqual(teams_before, teams_after)

        with Session(engine) as session:
            numbered_row = self._snapshot(session, ids["numbered"])
            self.assertEqual(numbered_row[0], "Probe Gap Station")
            self.assertEqual(numbered_row[1], "12")
            self.assertEqual(numbered_row[2:], before["numbered"][2:])
            bare_row = self._snapshot(session, ids["bare"])
            self.assertEqual(bare_row[0], "Probe Gap Station")
            self.assertIsNone(bare_row[1])
            self.assertEqual(bare_row[2:], before["bare"][2:])
            kept_row = self._snapshot(session, ids["kept"])
            self.assertEqual(kept_row[0], "Probe Gap Station")
            self.assertEqual(kept_row[1], "Keep Me")
            self.assertEqual(kept_row[2:], before["kept"][2:])
            opened_row = self._snapshot(session, ids["opened"])
            self.assertEqual(opened_row[0], "Probe Gap Station")
            self.assertEqual(opened_row[1], "1")
            self.assertEqual(opened_row[2:], before["opened"][2:])
            self.assertEqual(self._snapshot(session, ids["ecnl"]), before["ecnl"])
            self.assertEqual(self._snapshot(session, ids["pinned"]), before["pinned"])

            from app.mls_next import _remember_game
            from app.venue_corrections import load_name_corrections

            home = session.scalar(select(ScheduleTeam).where(ScheduleTeam.name == HOME))
            away = session.scalar(select(ScheduleTeam).where(ScheduleTeam.name == AWAY))
            assert home is not None and away is not None
            corrections = load_name_corrections(session)
            self.assertTrue(
                _remember_game(
                    session,
                    {
                        "external_id": 88001122,
                        "venue_name": "Probe Gap Station - 12",
                        "starts_at": "2026-11-04T18:00:00+00:00",
                        "completed": False,
                    },
                    home,
                    away,
                    corrections,
                )
            )
            self.assertTrue(
                _remember_game(
                    session,
                    {
                        "external_id": 88001123,
                        "venue_name": "Probe Gap Untouched Park",
                        "starts_at": "2026-11-04T19:00:00+00:00",
                        "completed": False,
                    },
                    home,
                    away,
                    corrections,
                )
            )
            session.commit()
            refreshed = session.scalar(
                select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 88001122)
            )
            untouched = session.scalar(
                select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 88001123)
            )
            assert refreshed is not None and untouched is not None
            self.assertEqual(refreshed.venue_name, "Probe Gap Station")
            self.assertEqual(refreshed.field_name, "12")
            self.assertEqual(refreshed.city, "")
            self.assertEqual(refreshed.state, "")
            self.assertEqual(untouched.venue_name, "Probe Gap Untouched Park")
            self.assertIsNone(untouched.field_name)

    def _snapshot(self, session: Session, game_id: int) -> tuple:
        game = session.get(ScheduleGame, game_id)
        assert game is not None
        return (
            game.venue_name,
            game.field_name,
            game.city,
            game.state,
            game.home_score,
            game.away_score,
            game.home_penalty_score,
            game.away_penalty_score,
            game.venue_lat,
            game.venue_lng,
            game.field_surface,
            game.source,
            game.status,
            game.home_team_id,
            game.away_team_id,
            game.starts_at,
        )


class FieldGapPageTests(unittest.TestCase):
    def test_collect_page_drops_the_rest(self) -> None:
        page, total = collect_page(range(10_600), 3, PAGE_SIZE)
        self.assertEqual(total, 10_600)
        self.assertEqual(page, list(range(100, 150)))
        self.assertEqual(len(page), PAGE_SIZE)

    def test_the_next_page_is_the_next_window(self) -> None:
        first, total = collect_page(range(PAGE_SIZE + 10), 1, PAGE_SIZE)
        second, again = collect_page(range(PAGE_SIZE + 10), 2, PAGE_SIZE)
        self.assertEqual(total, PAGE_SIZE + 10)
        self.assertEqual(again, total)
        self.assertEqual(len(first), PAGE_SIZE)
        self.assertEqual(second, list(range(PAGE_SIZE, PAGE_SIZE + 10)))
        self.assertTrue(set(first).isdisjoint(second))

    def test_a_corrected_name_drops_the_field_number(self) -> None:
        from app.ingestion.normalizer import stored_mls_place
        from app.venue_corrections import ComplexNameError, apply_name_correction, corrected_complex_name, trailing_pitch

        self.assertEqual(corrected_complex_name("Probe Gap Station - 12"), "Probe Gap Station")
        self.assertEqual(corrected_complex_name("Matt Park - Field 2"), "Matt Park")
        self.assertEqual(corrected_complex_name("IMG Academy Field - 11"), "IMG Academy Field")
        self.assertEqual(corrected_complex_name("Atlanta United Training Ground - 5"), "Atlanta United Training Ground")
        self.assertEqual(corrected_complex_name("PDA Soccer Complex - Field 5 Turf"), "PDA Soccer Complex")
        self.assertEqual(corrected_complex_name("McNamara Park - 11v11"), "McNamara Park - 11v11")
        street = "SF Glens TI Field - 620 Ave. I, Treasure Island, San Francisco, CA 94132"
        self.assertEqual(corrected_complex_name(street), street)
        self.assertEqual(trailing_pitch("Probe Gap Station - 12"), "12")
        self.assertEqual(trailing_pitch("Matt Park - Field 2"), "2")
        self.assertIsNone(trailing_pitch("McNamara Park - 11v11"))
        self.assertIsNone(trailing_pitch(street))
        published = "Atlanta United Training Ground - 5"
        self.assertEqual(apply_name_correction(published, {}), stored_mls_place(published))
        self.assertEqual(
            apply_name_correction("Probe Gap Station - 12", {"probe gap station - 12": "Probe Gap Station"}),
            ("Probe Gap Station", "12"),
        )
        with self.assertRaises(ComplexNameError):
            corrected_complex_name("TBD")
        with self.assertRaises(ComplexNameError):
            corrected_complex_name("   ")

    def test_location_name_uses_the_ingest_peel(self) -> None:
        self.assertEqual(location_name("Matt Park - Field 2", None), "Matt Park")
        self.assertEqual(location_name("Matt Park", "2"), "Matt Park")
        self.assertEqual(location_name("Matt Park - Field 2", "2"), "Matt Park")
        self.assertEqual(location_name("IMG Academy Field - 11", None), "IMG Academy Field")
        self.assertEqual(location_name("IMG Academy Field", "11"), "IMG Academy Field")
        self.assertEqual(location_name("Station - 12", None), "Station - 12")
        self.assertEqual(location_name("Atlanta United Training Ground - 5", None), "Atlanta United Training Ground - 5")
        self.assertEqual(location_name("Crocker Amazon Soccer Field 3", ""), "Crocker Amazon Soccer")
        self.assertEqual(location_name("  Probe Gap Park - Field 1  ", None), "Probe Gap Park")

    def test_a_page_past_the_end_is_empty(self) -> None:
        page, total = collect_page(range(10), 4, PAGE_SIZE)
        self.assertEqual(total, 10)
        self.assertEqual(page, [])
