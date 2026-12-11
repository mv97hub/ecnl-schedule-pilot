"""MLS NEXT parsing and the omitted-league ECNL response."""

from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from sqlmodel import SQLModel

from app.clubs import home_venues
from app.database import engine, ensure_mls_columns
from app.logos import copyable_crest_url
from app.main import app
from app.mls_next import parse_standings, upsert_parsed
from app.models import Base, Club, ConferenceStanding, ScheduleGame, ScheduleTeam
from app.places import geocode_complex, geocode_venue
from app.standings import normalize_age_for_league, normalize_age_group, normalize_tier

ECNL_CLUB = 8903101
MLS_CLUB_SOURCE = 8903612
ECNL_TEAM = "Probe MLS ECNL"
RL_TEAM = "Probe MLS RL"
MLS_TEAM = "Probe MLS Home"
AWAY_TEAM = "Probe MLS Away"
S3_CREST = "https://s3.amazonaws.com/images.totalglobalsports.com/ClubImages/Logos/probe.png"
KITMAN_CREST = "https://kitman.imgix.net/clubs/toronto.png"


def _payload() -> dict:
    return {
        "competition_season": {
            "age_groups": [{"id": 41, "name": "U19"}, {"id": 40, "name": "U17"}],
            "organisations": [
                {"id": MLS_CLUB_SOURCE, "name": MLS_TEAM, "logo_url": KITMAN_CREST},
                {"id": MLS_CLUB_SOURCE + 1, "name": AWAY_TEAM, "logo_url": KITMAN_CREST},
            ],
            "event_locations": [{"id": 1, "name": "Probe MLS Field"}],
            "competitions": [
                {"id": 1605, "name": "League"},
                {"id": 1607, "name": "MLS NEXT Flex"},
            ],
            "competition_season_stages": [
                {
                    "name": "League",
                    "competition_brackets": [
                        {
                            "name": "Northeast",
                            "gender": "male",
                            "age_group_id": 41,
                            "standings": [
                                {
                                    "squad_id": 8903747,
                                    "organisation_id": MLS_CLUB_SOURCE,
                                    "name": MLS_TEAM,
                                    "position": 2,
                                    "tiebreaker_values": {
                                        "matches_played": "3",
                                        "won_penalty_shootout": "1",
                                        "loss_penalty_shootout": "1",
                                        "tie_penalty_shootout": "1",
                                        "points_penalty_shootout": "4",
                                    },
                                },
                                {
                                    "squad_id": 8903748,
                                    "organisation_id": MLS_CLUB_SOURCE + 1,
                                    "name": AWAY_TEAM,
                                    "position": 1,
                                    "tiebreaker_values": {"matches_played": "3", "points_penalty_shootout": "9"},
                                },
                            ],
                        }
                    ],
                },
                {
                    "name": "Flex",
                    "competition_brackets": [
                        {
                            "name": "Flex Northeast",
                            "gender": "male",
                            "age_group_id": 41,
                            "standings": [
                                {
                                    "squad_id": 8903999,
                                    "organisation_id": MLS_CLUB_SOURCE,
                                    "name": "Probe MLS Flex",
                                    "position": 1,
                                }
                            ],
                        }
                    ],
                },
            ],
            "events": [
                {
                    "id": 8905001,
                    "competition_id": 1605,
                    "home_squad_id": 8903747,
                    "away_squad_id": 8903748,
                    "home_organisation_id": MLS_CLUB_SOURCE,
                    "away_organisation_id": MLS_CLUB_SOURCE + 1,
                    "home_squad_name": "U19",
                    "away_squad_name": "U19",
                    "event_location_id": 1,
                    "start_time": "2026-09-01T18:00:00Z",
                    "local_timezone": "America/Toronto",
                    "completed": True,
                    "home_score": 2,
                    "away_score": 2,
                    "home_penalty_shootout_score": 4,
                    "away_penalty_shootout_score": 2,
                },
                {
                    "id": 8905002,
                    "competition_id": 1607,
                    "home_squad_id": 8903747,
                    "away_squad_id": 8903748,
                    "home_organisation_id": MLS_CLUB_SOURCE,
                    "away_organisation_id": MLS_CLUB_SOURCE + 1,
                    "home_squad_name": "U19",
                    "away_squad_name": "U19",
                    "start_time": "2026-09-02T18:00:00Z",
                    "local_timezone": "America/New_York",
                    "completed": False,
                    "home_score": 1,
                    "away_score": 0,
                },
                {
                    "id": 8905003,
                    "competition_id": 1605,
                    "home_squad_id": 8903111,
                    "away_squad_id": 8903747,
                    "home_organisation_id": MLS_CLUB_SOURCE,
                    "away_organisation_id": MLS_CLUB_SOURCE + 1,
                    "home_squad_name": "U17B",
                    "away_squad_name": "U17",
                    "start_time": "2026-09-03T18:00:00Z",
                    "completed": False,
                },
            ],
        }
    }


class MlsParseTests(unittest.TestCase):
    def test_u19_flex_and_penalty_scores_stay_separate(self) -> None:
        parsed = parse_standings(_payload(), "MLS-NEXT")
        ages = {row["age_group"] for row in parsed["teams"]}
        names = {row["name"] for row in parsed["teams"]}
        self.assertEqual(ages, {"U19"})
        self.assertEqual(names, {MLS_TEAM, AWAY_TEAM})
        self.assertNotIn("Probe MLS Flex", names)
        self.assertEqual(parsed["teams"][0]["gender"], "boys")
        self.assertEqual(parsed["teams"][0]["city"], "")
        conference = parsed["conference_games"]
        self.assertEqual(len(conference), 1)
        self.assertEqual(conference[0]["home_score"], 2)
        self.assertEqual(conference[0]["away_score"], 2)
        self.assertEqual(conference[0]["home_penalty_score"], 4)
        self.assertFalse(conference[0]["attach_only"])
        flex = [row for row in parsed["flex_games"] if row["external_id"] == 8905002]
        self.assertEqual(len(flex), 1)
        self.assertTrue(flex[0]["attach_only"])
        special = [row for row in parsed["flex_games"] if row["external_id"] == 8905003]
        self.assertEqual(special[0]["age_group"], "U17")
        academy = parse_standings(_payload(), "MLS-NEXT-2")
        self.assertTrue(all(row["tier"] == "MLS-NEXT-2" for row in academy["teams"]))

    def test_crest_hosts(self) -> None:
        self.assertEqual(copyable_crest_url(S3_CREST), S3_CREST)
        self.assertEqual(copyable_crest_url(KITMAN_CREST), KITMAN_CREST)
        self.assertEqual(copyable_crest_url(KITMAN_CREST + "?w=100&h=100"), KITMAN_CREST + "?w=100&h=100")
        self.assertIsNone(copyable_crest_url("https://kitman.imgix.net/marks/mls-next.png"))
        self.assertIsNone(copyable_crest_url("https://kitman.imgix.net/marks/MLS-Crest.png"))
        self.assertIsNone(copyable_crest_url("https://kitman.imgix.net/marks/mls_crest.jpg"))
        self.assertIsNone(copyable_crest_url("https://kitman.imgix.net/marks/mlslogo.png"))
        self.assertIsNone(copyable_crest_url("https://example.com/crest.png"))

    def test_blank_city_is_not_geocoded(self) -> None:
        with patch("app.places._get", side_effect=AssertionError("geocode")), patch(
            "app.places.lookup_field_pin", side_effect=AssertionError("geocode")
        ):
            self.assertIsNone(geocode_complex("Probe MLS Field", "", "FL"))
            self.assertIsNone(geocode_venue("Probe MLS Field", "Tampa", ""))

    def test_ecnl_u19_alias_is_unchanged(self) -> None:
        self.assertEqual(normalize_age_group("U19"), "U18/19")
        self.assertEqual(normalize_age_for_league("U19", None), "U18/19")
        self.assertEqual(normalize_age_for_league("U19", "mls-next"), "U19")
        with self.assertRaises(ValueError) as raised:
            normalize_tier("MLS-NEXT")
        self.assertEqual(str(raised.exception), "tier must be ECNL or ECNL-RL")


class MlsApiTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        SQLModel.metadata.create_all(engine)
        ensure_mls_columns()
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with Session(engine) as session:
            team_ids = list(
                session.scalars(select(ScheduleTeam.id).where(ScheduleTeam.name.in_([ECNL_TEAM, RL_TEAM, MLS_TEAM, AWAY_TEAM]))).all()
            )
            if team_ids:
                session.execute(delete(ScheduleGame).where(ScheduleGame.home_team_id.in_(team_ids) | ScheduleGame.away_team_id.in_(team_ids)))
                session.execute(delete(ConferenceStanding).where(ConferenceStanding.team_id.in_(team_ids)))
                session.execute(delete(ScheduleTeam).where(ScheduleTeam.id.in_(team_ids)))
            session.execute(delete(Club).where(Club.name.in_([ECNL_TEAM, MLS_TEAM, AWAY_TEAM])))
            session.commit()

    def _seed(self) -> dict[str, int]:
        counts = upsert_parsed(parse_standings(_payload(), "MLS-NEXT"))
        self.assertGreater(counts["teams"], 0)
        self.assertGreater(counts["standings"], 0)
        kick = datetime(2026, 9, 4, 18, tzinfo=UTC)
        with Session(engine) as session:
            club = Club(id=ECNL_CLUB, name=ECNL_TEAM, source="athleteone", source_club_id=ECNL_CLUB)
            session.add(club)
            ecnl = ScheduleTeam(
                name=ECNL_TEAM,
                age_group="U15",
                tier="ECNL",
                conference="Southeast",
                city="Tampa",
                state="FL",
                gender="boys",
                source="athleteone",
                club_id=ECNL_CLUB,
            )
            rl = ScheduleTeam(
                name=RL_TEAM,
                age_group="U15",
                tier="ECNL-RL",
                conference="Florida",
                city="Orlando",
                state="FL",
                gender="boys",
                source="athleteone",
                club_id=ECNL_CLUB,
            )
            session.add_all([ecnl, rl])
            session.flush()
            mls = session.scalar(select(ScheduleTeam).where(ScheduleTeam.name == MLS_TEAM))
            assert mls is not None and mls.id is not None and ecnl.id is not None
            session.add(
                ScheduleGame(
                    home_team_id=ecnl.id,
                    away_team_id=rl.id,
                    starts_at=kick,
                    venue_name="Probe MLS ECNL Field",
                    city="Tampa",
                    state="FL",
                    timezone="America/New_York",
                    status="SCHEDULED",
                    is_conference_game=True,
                    competition_kind="conference",
                    source="athleteone",
                )
            )
            stored = {
                "ecnl": int(ecnl.id),
                "rl": int(rl.id),
                "mls": int(mls.id),
                "mls_club": int(mls.club_id or 0),
            }
            game = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905001))
            flex = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905002))
            assert game is not None and flex is not None
            self.assertIsNone(game.source_id)
            self.assertEqual(game.home_score, 2)
            self.assertEqual(game.away_score, 2)
            self.assertEqual(game.home_penalty_score, 4)
            self.assertEqual(game.away_penalty_score, 2)
            self.assertEqual(game.city, "")
            self.assertTrue(game.is_conference_game)
            self.assertFalse(flex.is_conference_game)
            self.assertEqual(flex.competition_kind, "tournament")
            self.assertEqual(mls.age_group, "U19")
            self.assertIsNone(mls.source_id)
            session.commit()
        return stored

    def test_omitted_league_matches_ecnl(self) -> None:
        ids = self._seed()
        with Session(engine) as session:
            game = session.scalar(select(ScheduleGame).where(ScheduleGame.source == "mls-assist", ScheduleGame.external_id == 8905001))
            assert game is not None
            game.city = "Toronto"
            game.state = "ON"
            session.commit()
        historical = {"id", "name", "age_group", "tier", "conference", "city", "state", "gender", "club_id", "club_key", "logo_url"}
        with TestClient(app) as client:
            teams = client.get("/teams", params={"gender": "boys", "q": "Probe MLS"})
            by_id = client.get("/teams", params={"ids": str(ids["mls"])})
            u19 = client.get("/teams", params={"gender": "boys", "age_group": "U19"})
            clubs = client.get("/clubs", params={"q": "Probe MLS", "all": "true"})
            direct = client.get(f"/clubs/{ids['mls_club']}")
            bad_tier = client.get("/standings", params={"conference": "Northeast", "tier": "MLS-NEXT", "age_group": "U15", "gender": "boys"})
            ecnl_table = client.get(
                "/standings",
                params={"conference": "Southeast", "tier": "ECNL", "age_group": "U15", "gender": "boys"},
            )
            mls_table = client.get(
                "/standings",
                params={"league": "mls-next", "conference": "Northeast", "tier": "MLS-NEXT", "age_group": "U19", "gender": "boys"},
            )
            alias = client.get(
                "/standings",
                params={"conference": "Northeast", "tier": "ECNL", "age_group": "U19", "gender": "boys"},
            )
            places = client.get("/locations", params={"search": "Probe MLS Field"})
            mls_places = client.get("/locations", params={"league": "mls-next", "search": "Probe MLS Field"})
            same_family = client.get("/head-to-head", params={"team_a_id": ids["ecnl"], "team_b_id": ids["rl"]})
            cross = client.get("/head-to-head", params={"team_a_id": ids["ecnl"], "team_b_id": ids["mls"]})

        self.assertEqual(teams.status_code, 200)
        rows = teams.json()
        names = [row["name"] for row in rows]
        self.assertIn(ECNL_TEAM, names)
        self.assertIn(RL_TEAM, names)
        self.assertNotIn(MLS_TEAM, names)
        ecnl_row = next(row for row in rows if row["name"] == ECNL_TEAM)
        self.assertTrue(historical <= set(ecnl_row))
        self.assertEqual(ecnl_row["league"], "ecnl")
        self.assertEqual(ecnl_row["tier"], "ECNL")
        self.assertEqual(ecnl_row["age_group"], "U15")
        self.assertEqual(ecnl_row["conference"], "Southeast")
        self.assertEqual(ecnl_row["city"], "Tampa")
        self.assertEqual(ecnl_row["state"], "FL")
        self.assertEqual(ecnl_row["gender"], "boys")
        self.assertEqual(ecnl_row["club_id"], ECNL_CLUB)
        self.assertIsNone(ecnl_row["logo_url"])

        self.assertEqual(by_id.status_code, 200)
        self.assertEqual(by_id.json()[0]["id"], ids["mls"])
        self.assertEqual(by_id.json()[0]["league"], "mls-next")
        self.assertEqual(by_id.json()[0]["age_group"], "U19")
        self.assertEqual(u19.status_code, 400)

        self.assertEqual(clubs.status_code, 200)
        club_names = [row["name"] for row in clubs.json()]
        self.assertIn(ECNL_TEAM, club_names)
        self.assertNotIn(MLS_TEAM, club_names)
        self.assertEqual(direct.status_code, 200)
        self.assertEqual(direct.json()["name"], MLS_TEAM)

        self.assertEqual(bad_tier.status_code, 400)
        self.assertEqual(bad_tier.json()["detail"], "tier must be ECNL or ECNL-RL")
        self.assertEqual(ecnl_table.status_code, 200)
        self.assertTrue(all(row["team_name"] != MLS_TEAM for row in ecnl_table.json()))
        self.assertEqual(alias.status_code, 200)
        self.assertEqual(mls_table.status_code, 200)
        order = [row["team_name"] for row in mls_table.json()]
        self.assertEqual(order, [AWAY_TEAM, MLS_TEAM])
        self.assertEqual(mls_table.json()[0]["rank"], 1)
        self.assertEqual(mls_table.json()[0]["points"], 9)
        self.assertEqual(mls_table.json()[1]["rank"], 2)
        self.assertEqual(mls_table.json()[1]["games_played"], 3)

        self.assertEqual(places.status_code, 200)
        self.assertFalse(any(row["venue_name"] == "Probe MLS Field" for row in places.json()))
        self.assertEqual(mls_places.status_code, 200)
        self.assertTrue(any(row["venue_name"] == "Probe MLS Field" and row["city"] == "Toronto" for row in mls_places.json()))

        self.assertEqual(same_family.status_code, 200)
        self.assertEqual(cross.status_code, 404)
        self.assertEqual(cross.json()["detail"], "Team not found")

    def test_blank_official_counts_come_from_league_games(self) -> None:
        payload = _payload()
        standings = payload["competition_season"]["competition_season_stages"][0]["competition_brackets"][0]["standings"]
        for row in standings:
            row.pop("tiebreaker_values", None)
        played = payload["competition_season"]["events"][0]
        played["home_score"] = 3
        played["away_score"] = 0
        upsert_parsed(parse_standings(payload, "MLS-NEXT"))
        with TestClient(app) as client:
            table = client.get(
                "/standings",
                params={"league": "mls-next", "conference": "Northeast", "tier": "MLS-NEXT", "age_group": "U19", "gender": "boys"},
            )
        self.assertEqual(table.status_code, 200)
        rows = table.json()
        self.assertEqual([row["team_name"] for row in rows], [MLS_TEAM, AWAY_TEAM])
        self.assertEqual(rows[0]["games_played"], 1)
        self.assertEqual(rows[0]["wins"], 1)
        self.assertEqual(rows[0]["points"], 3)
        self.assertEqual(rows[1]["games_played"], 1)
        self.assertEqual(rows[1]["points"], 0)

    def _away_id(self) -> int:
        with Session(engine) as session:
            away = session.scalar(select(ScheduleTeam).where(ScheduleTeam.name == AWAY_TEAM, ScheduleTeam.tier == "MLS-NEXT"))
        self.assertIsNotNone(away)
        assert away is not None and away.id is not None
        return int(away.id)

    def test_stored_zero_table_falls_back_to_played_games(self) -> None:
        ids = self._seed()
        with Session(engine) as session:
            for row in session.scalars(select(ConferenceStanding).where(ConferenceStanding.tier == "MLS-NEXT")).all():
                row.games_played = 0
                row.wins = 0
                row.losses = 0
                row.draws = 0
                row.goals_for = 0
                row.goals_against = 0
                row.goal_diff = 0
                row.points = 0
                row.points_per_game = 0
                row.table_rank = 1 if row.team_name == MLS_TEAM else 2
            session.commit()
        with TestClient(app) as client:
            table = client.get(
                "/standings",
                params={"league": "mls-next", "conference": "Northeast", "tier": "MLS-NEXT", "age_group": "U19", "gender": "boys", "mode": "official"},
            )
            matchup = client.get("/head-to-head", params={"team_a_id": ids["mls"], "team_b_id": self._away_id()})
        self.assertEqual(table.status_code, 200)
        rows = table.json()
        self.assertEqual([row["team_name"] for row in rows], [AWAY_TEAM, MLS_TEAM])
        self.assertEqual([row["rank"] for row in rows], [1, 2])
        self.assertEqual([row["games_played"] for row in rows], [1, 1])
        self.assertEqual([row["points"] for row in rows], [1, 1])
        self.assertEqual(matchup.status_code, 200, matchup.text)
        body = matchup.json()
        # Kitman still has this squad at position 1, with empty counting columns.
        # Matchup keeps conference_rank and shows the played-game place from Tables.
        self.assertEqual(body["team_a_stats"]["conference_rank"], 2)
        self.assertEqual(body["team_b_stats"]["conference_rank"], 1)
        self.assertIn("conference_rank", body["team_a_stats"])

    def test_matchup_keeps_published_rank_when_counts_are_filled(self) -> None:
        ids = self._seed()
        with Session(engine) as session:
            for row in session.scalars(select(ConferenceStanding).where(ConferenceStanding.tier == "MLS-NEXT")).all():
                row.table_rank = 1 if row.team_name == MLS_TEAM else 2
            session.commit()
        with TestClient(app) as client:
            table = client.get(
                "/standings",
                params={"league": "mls-next", "conference": "Northeast", "tier": "MLS-NEXT", "age_group": "U19", "gender": "boys", "mode": "official"},
            )
            matchup = client.get("/head-to-head", params={"team_a_id": ids["mls"], "team_b_id": self._away_id()})
        self.assertEqual(table.status_code, 200, table.text)
        rows = table.json()
        self.assertEqual([row["team_name"] for row in rows], [MLS_TEAM, AWAY_TEAM])
        self.assertEqual([row["rank"] for row in rows], [1, 2])
        self.assertGreater(rows[1]["points"], rows[0]["points"])
        self.assertEqual(matchup.status_code, 200, matchup.text)
        body = matchup.json()
        self.assertEqual(body["team_a_stats"]["conference_rank"], 1)
        self.assertEqual(body["team_b_stats"]["conference_rank"], 2)

    def test_flex_and_blank_city_stay_off_home_fields(self) -> None:
        ids = self._seed()
        with Session(engine) as session:
            games = list(session.scalars(select(ScheduleGame).where(ScheduleGame.home_team_id == ids["mls"])).all())
            self.assertEqual(home_venues(games, {ids["mls"]}), [])
            conference = next(game for game in games if game.is_conference_game)
            conference.city = "Toronto"
            conference.state = "ON"
            venues = home_venues(games, {ids["mls"]})
        self.assertEqual([row.venue_name for row in venues], ["Probe MLS Field"])

    def test_pitch_is_stored_and_scores_only_leaves_it(self) -> None:
        payload = _payload()
        locations = payload["competition_season"]["event_locations"]
        locations.append({"id": 2, "name": "Atlanta United Training Ground - 5"})
        locations.append({"id": 3, "name": "TBD"})
        locations[0]["name"] = "IMG Academy Field - 11"
        events = payload["competition_season"]["events"]
        events[1]["event_location_id"] = 2
        events.append(
            {
                "id": 8905004,
                "competition_id": 1605,
                "home_squad_id": 8903747,
                "away_squad_id": 8903748,
                "home_organisation_id": MLS_CLUB_SOURCE,
                "away_organisation_id": MLS_CLUB_SOURCE + 1,
                "home_squad_name": "U19",
                "away_squad_name": "U19",
                "event_location_id": 3,
                "start_time": "2026-09-04T18:00:00Z",
                "local_timezone": "America/New_York",
                "completed": False,
            }
        )
        counts = upsert_parsed(parse_standings(payload, "MLS-NEXT"))
        self.assertGreater(counts["standings"], 0)
        with Session(engine) as session:
            img = session.scalar(select(ScheduleGame).where(ScheduleGame.external_id == 8905001, ScheduleGame.source == "mls-assist"))
            ground = session.scalar(select(ScheduleGame).where(ScheduleGame.external_id == 8905002, ScheduleGame.source == "mls-assist"))
            tbd = session.scalar(select(ScheduleGame).where(ScheduleGame.external_id == 8905004, ScheduleGame.source == "mls-assist"))
            assert img is not None and ground is not None and tbd is not None
            self.assertEqual(img.venue_name, "IMG Academy Field")
            self.assertEqual(img.field_name, "11")
            self.assertEqual(img.city, "")
            self.assertEqual(img.state, "")
            self.assertIsNone(img.field_surface)
            self.assertEqual(img.home_score, 2)
            self.assertEqual(img.away_score, 2)
            self.assertEqual(ground.venue_name, "Atlanta United Training Ground - 5")
            self.assertIsNone(ground.field_name)
            self.assertEqual(ground.city, "")
            self.assertIsNone(ground.field_surface)
            self.assertEqual(tbd.venue_name, "TBD")
            self.assertIsNone(tbd.field_name)
            self.assertEqual(tbd.city, "")
            points = session.scalar(select(ConferenceStanding.points).where(ConferenceStanding.team_name == MLS_TEAM))
        self.assertEqual(points, 4)
        events[0]["home_score"] = 5
        locations[0]["name"] = "TBD"
        score_counts = upsert_parsed(parse_standings(payload, "MLS-NEXT"), scores_only=True)
        self.assertEqual(score_counts["scores"], 1)
        self.assertEqual(score_counts["standings"], 0)
        with Session(engine) as session:
            img = session.scalar(select(ScheduleGame).where(ScheduleGame.external_id == 8905001, ScheduleGame.source == "mls-assist"))
            assert img is not None
            self.assertEqual(img.venue_name, "IMG Academy Field")
            self.assertEqual(img.field_name, "11")
            self.assertEqual(img.city, "")
            self.assertEqual(img.home_score, 5)
            self.assertEqual(img.away_score, 2)
            points = session.scalar(select(ConferenceStanding.points).where(ConferenceStanding.team_name == MLS_TEAM))
        self.assertEqual(points, 4)

    def test_home_venues_collapse_on_the_cleaned_complex(self) -> None:
        from types import SimpleNamespace

        kick = datetime(2026, 9, 1, tzinfo=UTC)

        def game(name: str, city: str = "South Bradenton", state: str = "FL") -> SimpleNamespace:
            return SimpleNamespace(
                home_team_id=1,
                is_conference_game=True,
                venue_name=name,
                city=city,
                state=state,
                venue_lat=27.44,
                venue_lng=-82.61,
                starts_at=kick,
            )

        venues = home_venues(
            [
                game("IMG Academy Field - 11"),
                game("IMG Academy Field - 6"),
                game("IMG Academy Field"),
                game("Atlanta United Training Ground - 5", "Atlanta", "GA"),
                game("TBD", "", ""),
                game("Crocker Amazon Soccer Field - 5", "", ""),
            ],
            {1},
        )
        self.assertEqual(
            [row.venue_name for row in venues],
            ["Atlanta United Training Ground - 5", "IMG Academy Field"],
        )
        self.assertTrue(all(row.field_name is None for row in venues))
