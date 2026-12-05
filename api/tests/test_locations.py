"""Complex identity and profile ratings for the locations guide."""

from __future__ import annotations

import os
import sys
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from sqlmodel import SQLModel

from app.database import engine
from app.locations import make_venue_key
from app.main import app
from app.models import Base, Club, ScheduleGame, ScheduleTeam, VenueFieldPoint, VenueRating, VenueRecommendation, VenueTipVote
from app.places import PIN_RULE_MATCH

PROFILE = "probe-location-same"
OTHER = "probe-location-other"
SECRET = "probe-location-secret"


def _rating(venue_name: str, field_quality: int, comment: str, surface: str) -> dict[str, object]:
    return {
        "venue_name": venue_name,
        "city": "Probeville",
        "state": "FL",
        "field_quality": field_quality,
        "referees": 3,
        "parent_vibe": 5,
        "parking_access": 2,
        "amenities": 4,
        "surface_vote": surface,
        "comment": comment,
        "author_name": "U14 Parent",
    }


def _sign_in(client: TestClient, subject: str, email: str, name: str = "Probe Family") -> tuple[dict[str, str], int]:
    os.environ["AUTH_INTERNAL_SECRET"] = SECRET
    opened = client.post(
        "/auth/session",
        headers={"X-Internal-Auth": SECRET},
        json={
            "provider": "google",
            "subject": subject,
            "email": email,
            "email_verified": True,
            "display_name": name,
            "client": "web",
        },
    )
    assert opened.status_code == 200, opened.text
    body = opened.json()
    headers = {"Authorization": f"Bearer {body['token']}"}
    accepted = client.post("/auth/terms", json={"version": "ugc-1"}, headers=headers)
    assert accepted.status_code == 200, accepted.text
    return headers, int(body["user"]["id"])


class LocationGuideTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        SQLModel.metadata.create_all(engine)
        os.environ["AUTH_INTERNAL_SECRET"] = SECRET
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with engine.begin() as connection:
            if connection.execute(text("SELECT to_regclass('public.location_write_event')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM location_write_event
                        WHERE email LIKE '%@probe-location.test'
                           OR venue_key ILIKE '%|probeville|%'
                        """
                    )
                )
            if connection.execute(text("SELECT to_regclass('public.venue_rating')")).scalar() is not None:
                connection.execute(
                    text("DELETE FROM venue_rating WHERE city = 'Probeville' OR author_key LIKE 'probe-location-%'")
                )
            if connection.execute(text("SELECT to_regclass('public.venue_tip_vote')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM venue_tip_vote
                        WHERE author_key LIKE 'probe-location-%'
                           OR recommendation_id IN (
                             SELECT id FROM venue_recommendation
                             WHERE city = 'Probeville' OR author_key LIKE 'probe-location-%'
                           )
                        """
                    )
                )
            if connection.execute(text("SELECT to_regclass('public.venue_recommendation')")).scalar() is not None:
                connection.execute(
                    text(
                        "DELETE FROM venue_recommendation WHERE city = 'Probeville' OR author_key LIKE 'probe-location-%'"
                    )
                )
            if connection.execute(text("SELECT to_regclass('public.venue_field_point')")).scalar() is not None:
                connection.execute(
                    text("DELETE FROM venue_field_point WHERE city = 'Probeville' OR venue_name LIKE 'Probe Places %'")
                )
            if connection.execute(text("SELECT to_regclass('public.game')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM game
                        WHERE city = 'Probeville'
                           OR home_team_id IN (SELECT id FROM team WHERE name LIKE 'Probe Location %')
                           OR away_team_id IN (SELECT id FROM team WHERE name LIKE 'Probe Location %')
                        """
                    )
                )
            if connection.execute(text("SELECT to_regclass('public.team')")).scalar() is not None:
                connection.execute(text("DELETE FROM team WHERE name LIKE 'Probe Location %'"))
            if connection.execute(text("SELECT to_regclass('public.club')")).scalar() is not None:
                connection.execute(
                    text("DELETE FROM club WHERE id IN (8803301, 8803302, 8803303, 8803304) OR name LIKE 'Probe Location %'")
                )
            if connection.execute(text("SELECT to_regclass('public.auth_identity')")).scalar() is not None:
                connection.execute(
                    text(
                        """
                        DELETE FROM app_user
                        WHERE id IN (
                            SELECT user_id FROM auth_identity WHERE provider_subject LIKE 'probe-location-%'
                        )
                        """
                    )
                )

    def test_api_starts(self) -> None:
        with TestClient(app) as client:
            health = client.get("/health")
            listed = client.get("/locations")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["status"], "ok")
        self.assertEqual(listed.status_code, 200)
        self.assertIsInstance(listed.json(), list)

    def test_second_rating_updates_the_same_profile(self) -> None:
        with TestClient(app) as client:
            refused = client.post(
                "/locations/rate",
                json=_rating("Davis Park - Field 1", 4, "First", "GRASS"),
                headers={"X-Profile-Key": PROFILE},
            )
            self.assertEqual(refused.status_code, 401, refused.text)

            first_headers, user_id = _sign_in(client, PROFILE, "probe-location-a@probe-location.test", "First Family")
            again_headers, same_id = _sign_in(client, PROFILE, "probe-location-a@probe-location.test", "First Family")
            self.assertEqual(same_id, user_id)
            first = client.post("/locations/rate", json=_rating("Davis Park - Field 1", 4, "First", "GRASS"), headers=first_headers)
            self.assertEqual(first.status_code, 200, first.text)
            second = client.post(
                "/locations/rate",
                json=_rating("Davis Park - Field 2", 2, "Updated", "TURF"),
                headers=again_headers,
            )
            self.assertEqual(second.status_code, 200, second.text)
            body = second.json()
            self.assertEqual(body["ratings_count"], 1)
            self.assertEqual(body["field_quality"], 2)
            self.assertEqual(body["dominant_surface"], "TURF")
            self.assertEqual(body["venue_name"], "Davis Park")
            self.assertEqual(
                body["venue_key"],
                make_venue_key("Davis Park - Field 1", "Probeville", "FL"),
            )
            author_key = f"user:{user_id}"
            with Session(engine) as session:
                rows = list(session.scalars(select(VenueRating).where(VenueRating.author_key == author_key)).all())
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].field_quality, 2)
            self.assertEqual(rows[0].comment, "Updated")
            self.assertEqual(rows[0].venue_name, "Davis Park")
            self.assertEqual(rows[0].user_id, str(user_id))
            self.assertEqual(rows[0].author_name, "First Family")

            other_headers, other_id = _sign_in(client, OTHER, "probe-location-b@probe-location.test", "Second Family")
            other = client.post(
                "/locations/rate",
                json=_rating("Davis Park - Field 1", 5, "Other family", "GRASS"),
                headers=other_headers,
            )
            self.assertEqual(other.status_code, 200, other.text)
            self.assertEqual(other.json()["ratings_count"], 2)
            with Session(engine) as session:
                count = session.scalar(
                    select(func.count())
                    .select_from(VenueRating)
                    .where(VenueRating.author_key.in_([author_key, f"user:{other_id}"]))
                )
                kept = session.scalar(select(VenueRating).where(VenueRating.author_key == author_key))
            self.assertEqual(count, 2)
            self.assertIsNotNone(kept)
            assert kept is not None
            self.assertEqual(kept.field_quality, 2)
            self.assertIsNotNone(kept.updated_at)

    def test_field_numbers_roll_into_one_complex(self) -> None:
        self.assertEqual(
            make_venue_key("Davis Park - Field 1", "Probeville", "FL"),
            make_venue_key("Davis Park - Field 2", "Probeville", "FL"),
        )
        self.assertNotEqual(
            make_venue_key("Davis Park - Field 1", "Probeville", "FL"),
            make_venue_key("Other Park", "Probeville", "FL"),
        )
        future = datetime.now(UTC) + timedelta(days=14)
        past = datetime.now(UTC) - timedelta(days=14)
        with Session(engine) as session:
            home = ScheduleTeam(
                name="Probe Location Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe Location East",
                city="Probeville",
                state="FL",
                gender="boys",
            )
            away = ScheduleTeam(
                name="Probe Location Away",
                age_group="U14",
                tier="ECNL",
                conference="Probe Location East",
                city="Probeville",
                state="FL",
                gender="boys",
            )
            session.add_all((home, away))
            session.flush()

            def add_game(venue: str, starts: datetime, status: str, lat: float) -> None:
                session.add(
                    ScheduleGame(
                        home_team_id=home.id,
                        away_team_id=away.id,
                        starts_at=starts,
                        venue_name=venue,
                        city="Probeville",
                        state="FL",
                        timezone="America/New_York",
                        status=status,
                        home_score=1 if status == "COMPLETED" else None,
                        away_score=0 if status == "COMPLETED" else None,
                        venue_lat=lat,
                        venue_lng=-81.66,
                        field_surface="natural grass",
                    )
                )

            add_game("Davis Park - Field 1", future, "SCHEDULED", 30.33)
            add_game("Davis Park - Field 2", past, "COMPLETED", 30.33)
            add_game("Other Park", future, "SCHEDULED", 30.2)
            session.commit()

        with TestClient(app) as client:
            listed = client.get("/locations", params={"search": "Field 2", "state": "FL"})
            self.assertEqual(listed.status_code, 200, listed.text)
            matches = [row for row in listed.json() if row["city"] == "Probeville"]
            self.assertEqual([row["venue_name"] for row in matches], ["Davis Park"])
            card = matches[0]
            self.assertEqual(card["total_games"], 2)
            self.assertEqual(card["upcoming_games"], 1)
            self.assertIsNone(card["drive_minutes"])

            timed = client.get(
                "/locations",
                params={"search": "Davis Park", "state": "FL", "home_lat": 30.4, "home_lng": -81.6},
            )
            timed_card = next(row for row in timed.json() if row["city"] == "Probeville" and row["venue_name"] == "Davis Park")
            self.assertGreater(timed_card["drive_minutes"], 0)

            detail = client.get(
                "/locations/detail",
                params={"venue_name": "Davis Park - Field 1", "city": "Probeville", "state": "FL"},
            )
            self.assertEqual(detail.status_code, 200, detail.text)
            body = detail.json()
            self.assertEqual(body["venue_key"], card["venue_key"])
            self.assertEqual(body["venue_name"], "Davis Park")
            self.assertEqual(body["total_games"], 2)
            played = body["upcoming"] + body["recent"]
            self.assertEqual(len(played), 2)
            self.assertIn("directions", body["links"])
            self.assertIn("hotels", body["links"])
            self.assertIn("restaurants", body["links"])
            by_key = client.get("/locations/detail", params={"venue_key": card["venue_key"]})
            self.assertEqual(by_key.status_code, 200)
            self.assertEqual(by_key.json()["total_games"], 2)

    def test_tip_vote_is_one_per_profile_and_can_change(self) -> None:
        with TestClient(app) as client:
            author, author_id = _sign_in(client, "probe-location-tip", "probe-location-tip@probe-location.test", "Tip Family")
            voter, _voter_id = _sign_in(client, "probe-location-other-vote", "probe-location-vote@probe-location.test", "Vote Family")
            created = client.post(
                "/locations/recommendations",
                json={
                    "venue_name": "Davis Park - Field 2",
                    "city": "Probeville",
                    "state": "FL",
                    "category": "HOTEL",
                    "title": "Hampton Inn",
                    "rating": 4,
                    "review_text": "Free breakfast and a short drive.",
                    "tags": ["Free Breakfast", "Within 10 minutes of Fields"],
                    "author_name": "Typed Name",
                },
                headers=author,
            )
            self.assertEqual(created.status_code, 200, created.text)
            tip = created.json()
            self.assertEqual(tip["author_name"], "Tip Family")
            self.assertTrue(tip["created_at"])
            self.assertEqual(tip["upvotes"], 0)
            self.assertEqual(tip["downvotes"], 0)
            self.assertIsNone(tip["my_vote"])
            self.assertEqual(tip["venue_key"], make_venue_key("Davis Park - Field 1", "Probeville", "FL"))

            other = client.post(
                "/locations/recommendations",
                json={
                    "venue_name": "Davis Park - Field 1",
                    "city": "Probeville",
                    "state": "FL",
                    "category": "RESTAURANT",
                    "title": "Sideline Pizza",
                    "rating": 5,
                    "review_text": "Quick slices between games.",
                },
                headers=author,
            )
            self.assertEqual(other.status_code, 200, other.text)
            second = other.json()

            missing = client.post(f"/locations/recommendations/{tip['id']}/vote", json={"choice": "up"})
            self.assertEqual(missing.status_code, 401, missing.text)

            def vote(tip_id: int, choice: str, headers: dict[str, str]):
                return client.post(
                    f"/locations/recommendations/{tip_id}/vote",
                    json={"choice": choice},
                    headers=headers,
                )

            voted = vote(tip["id"], "up", author)
            self.assertEqual(voted.status_code, 200, voted.text)
            self.assertEqual(voted.json()["upvotes"], 1)
            self.assertEqual(voted.json()["downvotes"], 0)
            self.assertEqual(voted.json()["my_vote"], "up")
            again = vote(tip["id"], "up", author)
            self.assertEqual(again.json()["upvotes"], 1)
            self.assertEqual(again.json()["downvotes"], 0)
            changed = vote(tip["id"], "down", author)
            self.assertEqual(changed.json()["upvotes"], 0)
            self.assertEqual(changed.json()["downvotes"], 1)
            self.assertEqual(changed.json()["my_vote"], "down")
            other_profile = vote(tip["id"], "up", voter)
            self.assertEqual(other_profile.json()["upvotes"], 1)
            self.assertEqual(other_profile.json()["downvotes"], 1)
            self.assertEqual(other_profile.json()["my_vote"], "up")
            popular = vote(second["id"], "up", voter)
            self.assertEqual(popular.json()["upvotes"], 1)
            self.assertEqual(popular.json()["downvotes"], 0)

            with Session(engine) as session:
                row = session.get(VenueRecommendation, tip["id"])
                votes = session.scalars(select(VenueTipVote).where(VenueTipVote.recommendation_id == tip["id"])).all()
            self.assertIsNotNone(row)
            assert row is not None
            self.assertEqual(row.user_id, str(author_id))
            self.assertEqual(row.author_key, f"user:{author_id}")
            self.assertEqual(row.upvotes, 1)
            self.assertEqual(row.downvotes, 1)
            self.assertEqual(sorted(item.choice for item in votes), ["down", "up"])

            detail = client.get(
                "/locations/detail",
                params={"venue_key": tip["venue_key"]},
                headers=author,
            )
            self.assertEqual(detail.status_code, 200, detail.text)
            ordered_ids = [item["id"] for item in detail.json()["recommendations"]]
            self.assertLess(ordered_ids.index(second["id"]), ordered_ids.index(tip["id"]))
            hampton = next(item for item in detail.json()["recommendations"] if item["id"] == tip["id"])
            pizza = next(item for item in detail.json()["recommendations"] if item["id"] == second["id"])
            self.assertEqual(hampton["my_vote"], "down")
            self.assertIsNone(pizza["my_vote"])
            self.assertGreater(pizza["upvotes"] - pizza["downvotes"], hampton["upvotes"] - hampton["downvotes"])

    def test_club_directory_pools_home_fields(self) -> None:
        now = datetime.now(UTC)
        with Session(engine) as session:
            session.add_all(
                (
                    Club(id=8803301, name="Probe Location FC", logo_url="https://example.com/probe-location.png"),
                    Club(id=8803302, name="Probe Location Rival FC"),
                )
            )
            home = ScheduleTeam(
                name="Probe Location Home",
                age_group="U14",
                tier="ECNL",
                conference="Probe Location East",
                city="Probeville",
                state="FL",
                gender="boys",
                club_id=8803301,
            )
            rival = ScheduleTeam(
                name="Probe Location Rival",
                age_group="U14",
                tier="ECNL",
                conference="Probe Location East",
                city="Rivalton",
                state="GA",
                gender="boys",
                club_id=8803302,
            )
            session.add_all((home, rival))
            session.flush()

            def add_game(home_id: int, away_id: int, venue: str, city: str, state: str) -> None:
                session.add(
                    ScheduleGame(
                        home_team_id=home_id,
                        away_team_id=away_id,
                        starts_at=now + timedelta(days=3),
                        venue_name=venue,
                        city=city,
                        state=state,
                        timezone="America/New_York",
                        status="SCHEDULED",
                    )
                )

            add_game(home.id, rival.id, "Davis Park - Field 1", "Probeville", "FL")
            add_game(home.id, rival.id, "Davis Park - Field 2", "Probeville", "FL")
            add_game(home.id, rival.id, "Annex Grounds", "Probeville", "FL")
            add_game(rival.id, home.id, "Rival Stadium", "Rivalton", "GA")

            def add_pin(name: str, lat: float) -> None:
                session.add(
                    VenueFieldPoint(
                        venue_key=make_venue_key(name, "Probeville", "FL"),
                        venue_name=name,
                        city="Probeville",
                        state="FL",
                        status="found",
                        latitude=lat,
                        longitude=-81.66,
                        formatted_address=f"{name}, Probeville, FL",
                        pin_rule=PIN_RULE_MATCH,
                        fetched_at=now,
                    )
                )

            add_pin("Davis Park", 30.33)
            add_pin("Annex Grounds", 30.34)
            session.commit()

        with TestClient(app) as client:
            home_headers, _home_id = _sign_in(client, PROFILE, "probe-location-a@probe-location.test", "First Family")
            other_headers, _other_id = _sign_in(client, OTHER, "probe-location-b@probe-location.test", "Second Family")
            davis = _rating("Davis Park - Field 1", 4, "Main field", "GRASS")
            davis_again = _rating("Davis Park - Field 2", 2, "Other family", "TURF")
            annex = _rating("Annex Grounds", 2, "Annex", "TURF")
            annex["referees"] = 5
            annex["parent_vibe"] = 1
            annex["parking_access"] = 4
            annex["amenities"] = 3
            self.assertEqual(client.post("/locations/rate", json=davis, headers=home_headers).status_code, 200)
            self.assertEqual(client.post("/locations/rate", json=davis_again, headers=other_headers).status_code, 200)
            self.assertEqual(client.post("/locations/rate", json=annex, headers=home_headers).status_code, 200)

            def tip(venue: str, city: str, state: str, title: str) -> None:
                created = client.post(
                    "/locations/recommendations",
                    json={
                        "venue_name": venue,
                        "city": city,
                        "state": state,
                        "category": "HOTEL",
                        "title": title,
                        "rating": 4,
                        "review_text": f"Stay near {title}.",
                        "tags": ["Close to Fields"],
                    },
                    headers=home_headers,
                )
                self.assertEqual(created.status_code, 200, created.text)

            tip("Davis Park - Field 1", "Probeville", "FL", "Davis Inn")
            tip("Annex Grounds", "Probeville", "FL", "Annex Inn")
            tip("Rival Stadium", "Rivalton", "GA", "Rival Inn")

            missing = client.get("/locations/club", params={"club": "8803999"})
            self.assertEqual(missing.status_code, 404)

            listed = client.get("/locations/club", params={"club": "8803301"})
            self.assertEqual(listed.status_code, 200, listed.text)
            body = listed.json()
            self.assertEqual(body["club_name"], "Probe Location FC")
            self.assertEqual([row["venue_name"] for row in body["fields"]], ["Annex Grounds", "Davis Park"])
            davis_card = next(row for row in body["fields"] if row["venue_name"] == "Davis Park")
            annex_card = next(row for row in body["fields"] if row["venue_name"] == "Annex Grounds")
            self.assertEqual(davis_card["ratings_count"], 2)
            self.assertEqual(annex_card["ratings_count"], 1)
            self.assertEqual(davis_card["parking_access"], 2)
            self.assertEqual(annex_card["referees"], 5)
            self.assertNotIn("Rival Stadium", [row["venue_name"] for row in body["fields"]])

            aggregate = body["aggregate"]
            self.assertEqual(aggregate["ratings_count"], 3)
            self.assertEqual(aggregate["field_quality"], 2.67)
            self.assertEqual(aggregate["referees"], 3.67)
            self.assertEqual(aggregate["parent_vibe"], 3.67)
            self.assertEqual(aggregate["parking_access"], 2.67)
            self.assertEqual(aggregate["amenities"], 3.67)
            self.assertEqual(aggregate["overall"], 3.27)
            self.assertEqual(sorted(row["title"] for row in body["tips"]), ["Annex Inn", "Davis Inn"])
            self.assertEqual(sorted(row["venue_name"] for row in body["tips"]), ["Annex Grounds", "Davis Park"])
            self.assertTrue(all(row["created_at"] for row in body["tips"]))
            self.assertTrue(all(row["my_vote"] is None and row["downvotes"] == 0 for row in body["tips"]))

            davis_tip = next(row for row in body["tips"] if row["title"] == "Davis Inn")
            annex_tip = next(row for row in body["tips"] if row["title"] == "Annex Inn")
            up = client.post(
                f"/locations/recommendations/{davis_tip['id']}/vote",
                json={"choice": "up"},
                headers=home_headers,
            )
            down = client.post(
                f"/locations/recommendations/{annex_tip['id']}/vote",
                json={"choice": "down"},
                headers=home_headers,
            )
            self.assertEqual(up.status_code, 200, up.text)
            self.assertEqual(down.status_code, 200, down.text)
            ranked = client.get("/locations/club", params={"club": "8803301"}, headers=home_headers)
            self.assertEqual(ranked.status_code, 200, ranked.text)
            ordered = ranked.json()["tips"]
            self.assertEqual([row["title"] for row in ordered], ["Davis Inn", "Annex Inn"])
            self.assertEqual(ordered[0]["my_vote"], "up")
            self.assertEqual(ordered[1]["my_vote"], "down")
            self.assertGreater(
                ordered[0]["upvotes"] - ordered[0]["downvotes"],
                ordered[1]["upvotes"] - ordered[1]["downvotes"],
            )

            detail = client.get("/locations/detail", params={"venue_key": davis_card["venue_key"]})
            self.assertEqual(detail.status_code, 200, detail.text)
            self.assertEqual(detail.json()["club"]["name"], "Probe Location FC")
            self.assertIsNone(detail.json()["club"]["logo_url"])
            self.assertEqual(detail.json()["club"]["id"], 8803301)
            rival_view = client.get(
                "/locations/detail",
                params={"venue_key": davis_card["venue_key"], "club": "8803302"},
            )
            self.assertEqual(rival_view.json()["club"]["name"], "Probe Location FC")
            opened = client.get(
                "/locations/detail",
                params={"venue_key": davis_card["venue_key"], "club": "8803301"},
            )
            self.assertEqual(opened.json()["club"]["id"], 8803301)

            mapped = client.get("/locations/map/club", params={"club": "8803301"})
            self.assertEqual(mapped.status_code, 200, mapped.text)
            self.assertEqual(sorted(tip["title"] for tip in mapped.json()["tips"]), ["Annex Inn", "Davis Inn"])
            self.assertTrue(all(tip["category"] == "HOTEL" for tip in mapped.json()["tips"]))

    def test_places_match_conference_home_fields(self) -> None:
        """Places lists the same home fields as the club page. Showcase sites stay off both."""

        now = datetime.now(UTC)
        conference = (
            ("Probe Places Veterans Park", "Probeville", "FL", True, "conference"),
            ("Probe Places Indian Trails", "Probecoast", "FL", True, "conference"),
            ("Probe Places Clay County", "Probemiddle", "FL", True, "conference"),
        )
        neutral = (
            ("Probe Places Reach 11", "Probephx", "AZ", False, "showcase"),
            ("Probe Places MeSA", "Probegreer", "SC", False, "showcase"),
            ("Probe Places Georgia Sports Park", "Probeatl", "GA", False, "showcase"),
            ("Probe Places North Collier", "Probenaples", "FL", False, "showcase"),
            ("Probe Places Premier", "Probebrad", "FL", False, "showcase"),
        )
        with Session(engine) as session:
            session.add_all(
                (
                    Club(id=8803303, name="Probe Location Places FC"),
                    Club(id=8803304, name="Probe Location Places Rival"),
                )
            )
            home = ScheduleTeam(
                name="Probe Location Places",
                age_group="U15",
                tier="ECNL",
                conference="Probe Location East",
                city="Probeville",
                state="FL",
                gender="boys",
                club_id=8803303,
            )
            away = ScheduleTeam(
                name="Probe Location Places Away",
                age_group="U15",
                tier="ECNL",
                conference="Probe Location East",
                city="Rivalton",
                state="GA",
                gender="boys",
                club_id=8803304,
            )
            session.add_all((home, away))
            session.flush()
            for index, (venue, city, state, league, kind) in enumerate((*conference, *neutral)):
                session.add(
                    ScheduleGame(
                        home_team_id=home.id,
                        away_team_id=away.id,
                        starts_at=now + timedelta(days=2, hours=index),
                        venue_name=venue,
                        city=city,
                        state=state,
                        timezone="America/New_York",
                        status="SCHEDULED",
                        is_conference_game=league,
                        competition_kind=kind,
                    )
                )
                session.add(
                    VenueFieldPoint(
                        venue_key=make_venue_key(venue, city, state),
                        venue_name=venue,
                        city=city,
                        state=state,
                        status="found",
                        latitude=30.0 + index,
                        longitude=-81.0,
                        formatted_address=f"{venue}, {city}, {state}",
                        pin_rule=PIN_RULE_MATCH,
                        fetched_at=now,
                    )
                )
            session.commit()

        kept = sorted(row[0] for row in conference)
        dropped = [row[0] for row in neutral]
        with TestClient(app) as client:
            club = client.get("/clubs/8803303")
            self.assertEqual(club.status_code, 200, club.text)
            self.assertEqual([row["venue_name"] for row in club.json()["venues"]], kept)

            listed = client.get("/locations/club", params={"club": "8803303"})
            self.assertEqual(listed.status_code, 200, listed.text)
            body = listed.json()
            self.assertEqual(set(body), {"club_id", "club_name", "logo_url", "fields", "aggregate", "tips"})
            self.assertEqual([row["venue_name"] for row in body["fields"]], kept)
            self.assertTrue(set(dropped).isdisjoint(row["venue_name"] for row in body["fields"]))
            field_keys = {
                "venue_key",
                "venue_name",
                "city",
                "state",
                "field_quality",
                "referees",
                "parent_vibe",
                "parking_access",
                "amenities",
                "overall",
                "ratings_count",
                "dominant_surface",
                "listed_surface",
                "recommendations_count",
                "upcoming_games",
                "total_games",
                "drive_minutes",
            }
            self.assertEqual(set(body["fields"][0]), field_keys)

            mapped = client.get("/locations/map/club", params={"club": "8803303"})
            self.assertEqual(mapped.status_code, 200, mapped.text)
            map_body = mapped.json()
            self.assertEqual(set(map_body), {"club_id", "club_name", "fields", "tips"})
            self.assertEqual([row["venue_name"] for row in map_body["fields"]], kept)
            self.assertTrue(all(row["latitude"] is not None for row in map_body["fields"]))


if __name__ == "__main__":
    unittest.main()
