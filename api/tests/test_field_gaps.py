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
from app.locations import make_venue_key
from app.main import app
from app.models import Base, ScheduleGame, ScheduleTeam, VenueFieldPoint
from sqlmodel import SQLModel

SECRET = "probe-gap-secret"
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
                first = client.get("/admin/field-gaps", headers=headers)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertIn("no-store", first.headers.get("cache-control", ""))
            body = first.json()
            blank_ids = [row["id"] for row in body["blank_city_games"]]
            self.assertEqual([row["id"] for row in body["blank_city_games"] if row["name"].startswith("Probe Gap")], [blank_id, nbsp_id, spaces_id])
            self.assertNotIn(mls_tbd_id, blank_ids)
            self.assertNotIn(numbered_id, blank_ids)
            self.assertNotIn(ecnl_blank_id, blank_ids)
            blank_row = next(row for row in body["blank_city_games"] if row["id"] == blank_id)
            self.assertEqual(blank_row["name"], "Probe Gap Blank")
            self.assertEqual(blank_row["city"], "")
            self.assertEqual(blank_row["state"], "")
            self.assertTrue(blank_row["kickoff"].startswith("2026-09-01T18:00:00"))

            complexes = {row["name"]: row for row in body["unpinned_complexes"] if row["name"].startswith("Probe Gap")}
            self.assertEqual(set(complexes), {"Probe Gap Park", "Probe Gap Stadium TBD Annex"})
            self.assertEqual(complexes["Probe Gap Park"]["city"], "Tampa")
            self.assertEqual(complexes["Probe Gap Park"]["state"], "FL")
            self.assertEqual(complexes["Probe Gap Park"]["game_count"], 2)
            self.assertEqual(complexes["Probe Gap Park"]["venue_key"], make_venue_key("Probe Gap Park", "Tampa", "FL"))
            self.assertEqual(complexes["Probe Gap Stadium TBD Annex"]["game_count"], 1)
            self.assertNotIn("Probe Gap Pinned", complexes)
            self.assertNotIn("Probe Gap Miss", complexes)

            tbd_ids = {row["id"] for row in body["tbd_games"]}
            self.assertIn(mls_tbd_id, tbd_ids)
            self.assertIn(numbered_id, tbd_ids)
            self.assertIn(ecnl_tbd_id, tbd_ids)
            self.assertNotIn(annex_id, tbd_ids)
            self.assertNotIn(blank_id, tbd_ids)
            numbered_row = next(row for row in body["tbd_games"] if row["id"] == numbered_id)
            self.assertEqual(numbered_row["name"], "TBD - Field 2")
            self.assertLess(
                [row["id"] for row in body["tbd_games"]].index(ecnl_tbd_id),
                [row["id"] for row in body["tbd_games"]].index(mls_tbd_id),
            )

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
                second = client.get("/admin/field-gaps", headers=headers)
            self.assertEqual(second.status_code, 200, second.text)
            second_blank = [row["id"] for row in second.json()["blank_city_games"] if str(row["name"]).startswith("Probe Gap")]
            self.assertEqual(second_blank, [blank_id, added_id, nbsp_id, spaces_id])
            self.assertNotIn(added_id, blank_ids)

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
                listed = client.get("/admin/field-gaps", headers=headers)
            self.assertEqual(listed.status_code, 200, listed.text)
            row = next(item for item in listed.json()["unpinned_complexes"] if item["name"] == "Probe Gap Hand Park")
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
                again = client.get("/admin/field-gaps", headers=headers)
            self.assertEqual(again.status_code, 200, again.text)
            self.assertNotIn("Probe Gap Hand Park", [item["name"] for item in again.json()["unpinned_complexes"]])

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
