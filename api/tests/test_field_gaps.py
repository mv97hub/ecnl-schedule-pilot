"""The field-gaps admin list reads the database and does not write it."""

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
from app.field_gaps import PAGE_SIZE, collect_page
from app.locations import make_venue_key
from app.main import app
from app.models import Base, ScheduleGame, ScheduleTeam, VenueFieldPoint
from sqlmodel import SQLModel

SECRET = "probe-gap-secret"
_PAGE_PARAMS = {
    "blank_city_games": "blank_page",
    "unpinned_complexes": "complex_page",
    "tbd_games": "tbd_page",
}


def _probe_group_ended(name: str) -> bool:
    folded = name.casefold()
    return bool(folded) and not folded.startswith("probe gap") and folded >= "probe gaq"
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
            stop = False
            for row in block["rows"]:
                name = str(row["name"])
                if name.casefold().startswith("probe gap"):
                    found.append(row)
                elif _probe_group_ended(name):
                    stop = True
                    break
            covered += len(block["rows"])
            if stop or covered >= int(block["total"]) or not block["rows"]:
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
            spaces_id = int(spaces.id)
            nbsp_id = int(nbsp.id)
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
            self.assertEqual(client.post("/admin/field-gaps").status_code, 405)

            token = _sign_in(client, "probe-gap-admin", "myuranv97@gmail.com")
            headers = {"Authorization": f"Bearer {token}"}
            with (
                patch("app.places.geocode_complex", side_effect=AssertionError("geocode")),
                patch("app.places.geocode_city_point", side_effect=AssertionError("city")),
                patch("app.maps_check.read_maps_result", side_effect=AssertionError("maps")),
            ):
                blank_rows = self._ordered_games(
                    client,
                    headers,
                    "blank_city_games",
                    [blank_id, nbsp_id, spaces_id],
                    {ecnl_blank_id, mls_tbd_id, numbered_id},
                )
                blank_row = next(row for row in blank_rows if row["id"] == blank_id)
                self.assertEqual(blank_row["name"], "Probe Gap Blank")
                self.assertEqual(blank_row["city"], "")
                self.assertEqual(blank_row["state"], "")
                self.assertTrue(blank_row["kickoff"].startswith("2026-09-01T18:00:00"))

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
                second_blank = self._ordered_games(
                    client,
                    headers,
                    "blank_city_games",
                    [blank_id, added_id, nbsp_id, spaces_id],
                    {ecnl_blank_id},
                )
            self.assertNotIn(added_id, [row["id"] for row in blank_rows])
            self.assertEqual([row["id"] for row in second_blank], [blank_id, added_id, nbsp_id, spaces_id])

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
        for key in ("blank_city_games", "unpinned_complexes", "tbd_games"):
            block = body[key]
            self.assertGreaterEqual(block["total"], added)
            self.assertEqual(block["page"], 1)
            self.assertLessEqual(len(block["rows"]), PAGE_SIZE)
            self.assertLess(len(block["rows"]), block["total"])
            self.assertEqual(second[key]["page"], 2)
            self.assertGreater(len(second[key]["rows"]), 0)
            self.assertLessEqual(len(second[key]["rows"]), PAGE_SIZE)
            first_ids = [row.get("id", row.get("venue_key")) for row in block["rows"]]
            second_ids = [row.get("id", row.get("venue_key")) for row in second[key]["rows"]]
            self.assertTrue(set(first_ids).isdisjoint(second_ids))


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

    def test_a_page_past_the_end_is_empty(self) -> None:
        page, total = collect_page(range(10), 4, PAGE_SIZE)
        self.assertEqual(total, 10)
        self.assertEqual(page, [])
