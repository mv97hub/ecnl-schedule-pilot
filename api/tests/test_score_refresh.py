"""Score refresh updates today's status and scores and does not download the league."""

from __future__ import annotations

import ast
import io
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import load_league
import refresh_scores
from app.database import engine
from app.models import DataRefresh, LeagueEvent, ScheduleGame, ScheduleTeam, TeamEvent
from app.refresh import RefreshCounts, complete_refresh, ensure_refresh_tables, open_refresh
from app.score_refresh import catalog_covers, is_score_candidate, schedule_url, standings_url

ET = ZoneInfo("America/New_York")
PT = ZoneInfo("America/Los_Angeles")
# 2026-12-04 19:30 in America/New_York.
NOW = datetime(2026, 12, 5, 0, 30, tzinfo=UTC)
# 2026-12-05 00:30 in America/New_York, still 2026-12-04 in America/Los_Angeles.
PACIFIC_NOW = datetime(2026, 12, 5, 5, 30, tzinfo=UTC)
EVENT = 919900101
FLIGHT = 11
KEEP_LINK = "https://example.test/keep"


def _at(zone: ZoneInfo, year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=zone)


def _instant(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class ScoreRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        ensure_refresh_tables()
        self._cleanup()
        with engine.connect() as connection:
            self._refresh_floor = int(connection.execute(text("SELECT COALESCE(MAX(id), 0) FROM data_refresh")).scalar() or 0)

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    DELETE FROM game
                    WHERE source_id BETWEEN 920000100 AND 920000199
                       OR source_id = 920000999
                       OR home_team_id IN (
                            SELECT id FROM team
                            WHERE name LIKE 'Score Probe %' OR source_id BETWEEN 920000010 AND 920000099
                       )
                       OR away_team_id IN (
                            SELECT id FROM team
                            WHERE name LIKE 'Score Probe %' OR source_id BETWEEN 920000010 AND 920000099
                       )
                    """
                )
            )
            connection.execute(
                text(
                    """
                    DELETE FROM team_event
                    WHERE source_team_id BETWEEN 920000010 AND 920000099
                       OR event_name LIKE 'Score Probe %'
                    """
                )
            )
            connection.execute(
                text(
                    """
                    DELETE FROM team
                    WHERE name LIKE 'Score Probe %' OR source_id BETWEEN 920000010 AND 920000099
                    """
                )
            )
            connection.execute(text("DELETE FROM league_event WHERE name LIKE 'Score Probe %'"))
            connection.execute(text("DELETE FROM data_refresh WHERE error LIKE '%score-probe-failure%'"))
            floor = getattr(self, "_refresh_floor", None)
            if floor is not None:
                connection.execute(text("DELETE FROM data_refresh WHERE id > :floor"), {"floor": floor})

    def _counts(self) -> tuple[int, int, int]:
        with engine.connect() as connection:
            teams = connection.execute(text("SELECT count(*) FROM team")).scalar()
            games = connection.execute(text("SELECT count(*) FROM game")).scalar()
            standings = connection.execute(text("SELECT count(*) FROM conference_standing")).scalar()
        return int(teams or 0), int(games or 0), int(standings or 0)

    def _team(self, session: Session, source_id: int, name: str) -> ScheduleTeam:
        team = ScheduleTeam(
            name=name,
            age_group="U15",
            tier="ECNL",
            conference="Score Probe",
            city="Jacksonville",
            state="FL",
            source_id=source_id,
            gender="boys",
        )
        session.add(team)
        session.flush()
        return team

    def _game(
        self,
        session: Session,
        home: ScheduleTeam,
        away: ScheduleTeam,
        kickoff: datetime,
        source_id: int | None,
        *,
        timezone_name: str = "America/New_York",
        status: str = "SCHEDULED",
        home_score: int | None = None,
        away_score: int | None = None,
        conference: bool = True,
        kind: str = "conference",
        venue: str = "Probe Score Park",
    ) -> ScheduleGame:
        game = ScheduleGame(
            home_team_id=home.id,
            away_team_id=away.id,
            starts_at=kickoff,
            venue_name=venue,
            city="Jacksonville",
            state="FL",
            timezone=timezone_name,
            event="Group Play",
            status=status,
            home_score=home_score,
            away_score=away_score,
            is_conference_game=conference,
            competition_kind=kind,
            source_id=source_id,
            stream_link=KEEP_LINK,
            field_name="Field 1",
        )
        session.add(game)
        session.flush()
        return game

    def _squad(
        self,
        session: Session,
        team: ScheduleTeam | None,
        event_id: int,
        flight_id: int,
        *,
        source_team_id: int | None = None,
        kind: str = "league",
        name: str = "Score Probe Flight",
    ) -> None:
        session.add(
            TeamEvent(
                source_team_id=source_team_id if source_team_id is not None else int(team.source_id),
                event_id=event_id,
                flight_id=flight_id,
                team_id=team.id if team is not None else None,
                age_group="U15",
                gender="boys",
                tier="ECNL",
                event_name=name,
                flight_name=f"Flight {flight_id}",
                kind=kind,
            )
        )

    def _catalog(
        self,
        session: Session,
        source_event_id: int,
        start: date,
        end: date,
        *,
        name: str,
        kind: str = "showcase",
    ) -> None:
        session.add(
            LeagueEvent(
                source_event_id=source_event_id,
                name=name,
                season="2026-27",
                org_id=12,
                gender="boys",
                kind=kind,
                start_date=start,
                end_date=end,
            )
        )

    def _row(self, source_id: int) -> tuple:
        with engine.connect() as connection:
            return connection.execute(
                text(
                    """
                    SELECT status, home_score, away_score, venue_name, city, state, timezone, event,
                           is_conference_game, competition_kind, stream_link, field_name, starts_at
                    FROM game WHERE source_id = :source_id
                    """
                ),
                {"source_id": source_id},
            ).one()

    def _refreshes(self) -> list[DataRefresh]:
        with Session(engine) as session:
            return list(
                session.scalars(select(DataRefresh).where(DataRefresh.id > self._refresh_floor).order_by(DataRefresh.id)).all()
            )

    def _run(self, schedules: dict[tuple[int, int], list], standings: dict[int, dict] | None = None, now: datetime = NOW) -> int:
        calls: list[str] = []

        def fake(url: str):
            if "theecnl.com" in url or "zippopotam" in url or "athleteone.com" not in url:
                raise AssertionError(url)
            if "get-schedules-by-flight" not in url and "get-event-schedule-or-standings" not in url:
                raise AssertionError(url)
            calls.append(url)
            if "get-event-schedule-or-standings" in url:
                event_id = int(url.rstrip("/").split("/")[-1])
                if standings is None or event_id not in standings:
                    raise AssertionError(url)
                return standings[event_id]
            parts = url.rstrip("/").split("/")
            key = (int(parts[-3]), int(parts[-2]))
            if key not in schedules:
                raise AssertionError(url)
            return schedules[key]

        self.calls = calls
        stdout = io.StringIO()
        with (
            patch("app.score_refresh.get_json", side_effect=fake),
            patch("urllib.request.urlopen", side_effect=AssertionError("network")),
            patch("load_league.download_league", side_effect=AssertionError("download_league")) as download,
            patch("load_league.load", side_effect=AssertionError("load")) as full_load,
            patch("load_league.refresh_scores", side_effect=AssertionError("json-scores")) as json_scores,
            patch("app.capture.capture_live", side_effect=AssertionError("capture_live")) as capture,
            patch("app.standings.replace_ecnl_standings", side_effect=AssertionError("standings")) as standings_fn,
            patch("app.ingestion.national_events._discover_pages", side_effect=AssertionError("theecnl")) as pages,
            patch("app.ingestion.national_events._fetch_text", side_effect=AssertionError("theecnl")) as page_fetch,
            patch("load_league.ZipLookup", side_effect=AssertionError("zip")) as zips,
            redirect_stdout(stdout),
        ):
            code = refresh_scores.run(now=now)
        for mocked in (download, full_load, json_scores, capture, standings_fn, pages, page_fetch, zips):
            mocked.assert_not_called()
        self.output = stdout.getvalue()
        self.assertNotIn("theecnl.com", self.output)
        return code

    def test_local_day_includes_an_earlier_kickoff_and_excludes_other_days(self) -> None:
        self.assertTrue(is_score_candidate(_at(ET, 2026, 12, 4, 12), "America/New_York", NOW))
        self.assertTrue(is_score_candidate(_at(ET, 2026, 12, 4, 21), "America/New_York", NOW))
        self.assertFalse(is_score_candidate(_at(ET, 2026, 12, 3, 21), "America/New_York", NOW))
        self.assertFalse(is_score_candidate(_at(ET, 2026, 12, 5, 10), "America/New_York", NOW))
        self.assertTrue(is_score_candidate(_at(ET, 2026, 12, 4, 18), "", NOW))
        self.assertTrue(is_score_candidate(_at(ET, 2026, 12, 4, 18), "Not/AZone", NOW))
        self.assertTrue(is_score_candidate(_at(PT, 2026, 12, 4, 20), "America/Los_Angeles", PACIFIC_NOW))
        self.assertFalse(is_score_candidate(_at(ET, 2026, 12, 4, 22), "America/New_York", PACIFIC_NOW))
        self.assertTrue(is_score_candidate(_at(ET, 2026, 12, 5, 10), "America/New_York", PACIFIC_NOW))
        self.assertTrue(catalog_covers(date(2026, 12, 4), date(2026, 12, 4), {date(2026, 12, 4)}))
        self.assertTrue(catalog_covers(date(2026, 12, 1), date(2026, 12, 6), {date(2026, 12, 4)}))
        self.assertFalse(catalog_covers(date(2026, 12, 5), date(2026, 12, 6), {date(2026, 12, 4)}))
        self.assertFalse(catalog_covers(None, date(2026, 12, 4), {date(2026, 12, 4)}))
        self.assertFalse(catalog_covers(date(2026, 12, 4), None, {date(2026, 12, 4)}))
        self.assertTrue(
            catalog_covers(date(2026, 12, 4), date(2026, 12, 4), {date(2026, 12, 5), date(2026, 12, 4)})
        )

    def test_updates_today_scores_from_one_flight_and_leaves_other_fields(self) -> None:
        with Session(engine) as session:
            home, away = self._team(session, 920000011, "Score Probe Home"), self._team(session, 920000012, "Score Probe Away")
            self._squad(session, home, EVENT, FLIGHT)
            self._squad(session, away, EVENT, FLIGHT)
            self._squad(session, home, 919900199, 99, name="Score Probe Old League")
            self._squad(session, home, 919900150, 50, kind="showcase", name="Score Probe Showcase Squad")
            self._squad(session, away, 919900150, 50, kind="showcase", name="Score Probe Showcase Squad")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 12), 920000101, status="COMPLETED", home_score=1, away_score=0, venue="Park 101")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 21), 920000102, venue="Park 102")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 15), 920000103, status="COMPLETED", home_score=1, away_score=0, venue="Park 103")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 16), 920000104, status="COMPLETED", home_score=3, away_score=2, venue="Park 104")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 13), 920000105, venue="Park 105")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 14), 920000106, venue="Park 106")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 12), 920000107, timezone_name="", venue="Park 107")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 18), 920000108, timezone_name="Not/AZone", venue="Park 108")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 11), None, venue="Park null")
            yesterday_home = self._team(session, 920000021, "Score Probe Yesterday Home")
            yesterday_away = self._team(session, 920000022, "Score Probe Yesterday Away")
            self._squad(session, yesterday_home, 919900103, 13, name="Score Probe Yesterday")
            self._squad(session, yesterday_away, 919900103, 13, name="Score Probe Yesterday")
            self._game(session, yesterday_home, yesterday_away, _at(ET, 2026, 12, 3, 18), 920000109, venue="Park 109")
            tomorrow_home = self._team(session, 920000031, "Score Probe Tomorrow Home")
            tomorrow_away = self._team(session, 920000032, "Score Probe Tomorrow Away")
            self._squad(session, tomorrow_home, 919900104, 14, name="Score Probe Tomorrow")
            self._squad(session, tomorrow_away, 919900104, 14, name="Score Probe Tomorrow")
            self._game(session, tomorrow_home, tomorrow_away, _at(ET, 2026, 12, 5, 10), 920000110, venue="Park 110")
            session.commit()

        before = {source: self._row(source) for source in range(920000101, 920000111)}
        counts = self._counts()
        payload = [
            _match(920000101, 2, 1),
            _match(920000102, 0, 0),
            {"matchID": 920000103, "flagText": "Postponed", "hometeamscore": 1, "awayteamscore": 0, "isactive": 1},
            {"matchID": 920000104, "flagText": "Cancelled", "hometeamscore": 3, "awayteamscore": 2, "isactive": 1},
            _match(920000105, 8, 8, active=0),
            _match(920000107, 4, 4),
            _match(920000108, 5, 1),
            _match(920000999, 9, 9),
            _match(920000109, 9, 9),
            _match(920000110, 9, 9),
        ]
        code = self._run({(EVENT, FLIGHT): payload, (919900199, 99): [_match(920000101, 9, 9)], (919900103, 13): [_match(920000109, 9, 9)], (919900104, 14): [_match(920000110, 9, 9)], (919900150, 50): [_match(920000101, 9, 9)]})
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [schedule_url(EVENT, FLIGHT)])
        self.assertIn("Score refresh success", self.output)
        self.assertIn("candidates=9", self.output)
        self.assertIn("flights=1", self.output)
        self.assertIn("standings_lookups=0", self.output)
        self.assertIn("skipped=0", self.output)
        self.assertIn("scores=6", self.output)
        self.assertEqual(self._counts(), counts)
        self.assertEqual(self._row(920000101), _replaced(before[920000101], "COMPLETED", 2, 1))
        self.assertEqual(self._row(920000102), _replaced(before[920000102], "COMPLETED", 0, 0))
        self.assertEqual(self._row(920000103), _replaced(before[920000103], "POSTPONED", None, None))
        self.assertEqual(self._row(920000104), _replaced(before[920000104], "CANCELLED", None, None))
        self.assertEqual(self._row(920000105), before[920000105])
        self.assertEqual(self._row(920000106), before[920000106])
        self.assertEqual(self._row(920000107), _replaced(before[920000107], "COMPLETED", 4, 4))
        self.assertEqual(self._row(920000108), _replaced(before[920000108], "COMPLETED", 5, 1))
        self.assertEqual(self._row(920000109), before[920000109])
        self.assertEqual(self._row(920000110), before[920000110])
        self.assertEqual(_instant(self._row(920000101).starts_at), _instant(before[920000101].starts_at))
        with engine.connect() as connection:
            self.assertIsNone(connection.execute(text("SELECT id FROM game WHERE source_id = 920000999")).scalar())
            null_game = connection.execute(text("SELECT status, stream_link FROM game WHERE source_id IS NULL AND venue_name = 'Park null'")).one()
        self.assertEqual((null_game.status, null_game.stream_link), ("SCHEDULED", KEEP_LINK))

        code = self._run({(EVENT, FLIGHT): payload})
        self.assertEqual(code, 0)
        self.assertIn("scores=0", self.output)
        rows = self._refreshes()
        self.assertEqual([row.job for row in rows], ["schedule", "schedule"])
        self.assertEqual([(row.teams_count, row.games_count, row.scores_count, row.status) for row in rows], [(0, 0, 6, "success"), (0, 0, 0, "success")])

    def test_game_without_stored_flight_is_skipped(self) -> None:
        with Session(engine) as session:
            home, away = self._team(session, 920000041, "Score Probe Skip Home"), self._team(session, 920000042, "Score Probe Skip Away")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 12), 920000141)
            self._catalog(session, 919900180, date(2026, 12, 1), date(2026, 12, 2), name="Score Probe Expired")
            self._squad(session, home, 919900180, 80, kind="showcase", name="Score Probe Expired")
            session.commit()
        before = self._row(920000141)
        code = self._run({(919900180, 80): [_match(920000141, 6, 1)]})
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [])
        self.assertEqual(self._row(920000141), before)
        self.assertIn("flights=0", self.output)
        self.assertIn("standings_lookups=0", self.output)
        self.assertIn("skipped=1", self.output)
        self.assertIn("scores=0", self.output)
        self.assertTrue(callable(load_league.refresh_scores))
        self.assertIsNot(load_league.refresh_scores, refresh_scores.run)

    def test_national_event_with_stored_flights_does_not_call_standings(self) -> None:
        with Session(engine) as session:
            home, away = self._team(session, 920000051, "Score Probe National Home"), self._team(session, 920000052, "Score Probe National Away")
            self._catalog(session, 919900201, date(2026, 12, 4), date(2026, 12, 6), name="Score Probe Phoenix")
            self._catalog(session, 919900202, date(2026, 12, 1), date(2026, 12, 2), name="Score Probe Old Phoenix")
            self._squad(session, home, 919900201, 21, kind="showcase", name="Score Probe Phoenix")
            self._squad(session, away, 919900201, 21, kind="showcase", name="Score Probe Phoenix")
            self._squad(session, home, 919900201, 22, kind="showcase", name="Score Probe Phoenix")
            self._squad(session, home, 919900202, 23, kind="showcase", name="Score Probe Old Phoenix")
            self._squad(session, home, 919900203, 24, kind="league", name="Score Probe Conference Only")
            self._game(
                session,
                home,
                away,
                _at(ET, 2026, 12, 4, 16),
                920000151,
                conference=False,
                kind="showcase",
                venue="Park National",
            )
            session.commit()
        before = self._row(920000151)
        code = self._run(
            {
                (919900201, 21): [_match(920000151, 4, 3)],
                (919900201, 22): [],
                (919900202, 23): [_match(920000151, 9, 9)],
                (919900203, 24): [_match(920000151, 9, 9)],
            }
        )
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [schedule_url(919900201, 21), schedule_url(919900201, 22)])
        self.assertNotIn("get-event-schedule-or-standings", " ".join(self.calls))
        self.assertEqual(self._row(920000151), _replaced(before, "COMPLETED", 4, 3))
        self.assertIn("standings_lookups=0", self.output)
        self.assertIn("scores=1", self.output)

    def test_national_event_without_stored_flights_calls_standings_once(self) -> None:
        with Session(engine) as session:
            home, away = self._team(session, 920000061, "Score Probe Open Home"), self._team(session, 920000062, "Score Probe Open Away")
            self._catalog(session, 919900301, date(2026, 12, 4), date(2026, 12, 4), name="Score Probe Open")
            self._game(
                session,
                home,
                away,
                _at(ET, 2026, 12, 4, 17),
                920000161,
                conference=False,
                kind="tournament",
            )
            session.commit()
        standings = {
            919900301: {
                "boysDivAndFlightList": [
                    {
                        "divisionName": "BU15",
                        "flightList": [
                            {"flightID": 31, "flightName": "East"},
                            {"flightID": 32, "flightName": "West"},
                        ],
                    }
                ]
            }
        }
        code = self._run(
            {
                (919900301, 31): [_match(920000161, 5, 1)],
                (919900301, 32): [_match(920000998, 1, 1)],
            },
            standings=standings,
        )
        self.assertEqual(code, 0)
        self.assertEqual(
            self.calls,
            [standings_url(919900301), schedule_url(919900301, 31), schedule_url(919900301, 32)],
        )
        self.assertEqual(self.calls.count(standings_url(919900301)), 1)
        status, home_score, away_score = self._row(920000161)[:3]
        self.assertEqual((status, home_score, away_score), ("COMPLETED", 5, 1))
        with engine.connect() as connection:
            self.assertIsNone(connection.execute(text("SELECT id FROM game WHERE source_id = 920000998")).scalar())
            self.assertEqual(connection.execute(text("SELECT count(*) FROM team WHERE name LIKE 'Score Probe Open %'")).scalar(), 2)
        self.assertIn("standings_lookups=1", self.output)
        self.assertIn("skipped=0", self.output)

    def test_pacific_game_uses_catalog_dates_for_that_local_day(self) -> None:
        with Session(engine) as session:
            home, away = self._team(session, 920000071, "Score Probe Pacific Home"), self._team(session, 920000072, "Score Probe Pacific Away")
            self._catalog(session, 919900401, date(2026, 12, 4), date(2026, 12, 4), name="Score Probe Pacific")
            self._squad(session, home, 919900401, 41, kind="showcase", name="Score Probe Pacific")
            self._squad(session, away, 919900401, 41, kind="showcase", name="Score Probe Pacific")
            self._game(
                session,
                home,
                away,
                _at(PT, 2026, 12, 4, 20),
                920000171,
                timezone_name="America/Los_Angeles",
                conference=False,
                kind="showcase",
            )
            session.commit()
        code = self._run({(919900401, 41): [_match(920000171, 1, 0)]}, now=PACIFIC_NOW)
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [schedule_url(919900401, 41)])
        self.assertEqual(self._row(920000171)[:3], ("COMPLETED", 1, 0))

    def test_covering_national_event_is_read_when_no_game_is_today(self) -> None:
        with Session(engine) as session:
            self._catalog(session, 919900501, date(2026, 12, 4), date(2026, 12, 4), name="Score Probe Idle")
            self._squad(session, None, 919900501, 51, source_team_id=920000081, kind="showcase", name="Score Probe Idle")
            session.commit()
        code = self._run({(919900501, 51): [_match(920000181, 2, 2)]})
        self.assertEqual(code, 0)
        self.assertEqual(self.calls, [schedule_url(919900501, 51)])
        self.assertIn("candidates=0", self.output)
        self.assertIn("scores=0", self.output)
        with engine.connect() as connection:
            self.assertIsNone(connection.execute(text("SELECT id FROM game WHERE source_id = 920000181")).scalar())

    def test_failure_keeps_the_previous_success_and_the_score(self) -> None:
        with Session(engine) as session:
            home, away = self._team(session, 920000091, "Score Probe Fail Home"), self._team(session, 920000092, "Score Probe Fail Away")
            self._squad(session, home, 919900601, 61, name="Score Probe Fail")
            self._squad(session, away, 919900601, 61, name="Score Probe Fail")
            self._game(session, home, away, _at(ET, 2026, 12, 4, 12), 920000191)
            session.commit()
        success_at = datetime(2026, 10, 1, 0, 5, tzinfo=UTC)
        success_id = open_refresh(datetime(2026, 10, 1, tzinfo=UTC), job="schedule")
        complete_refresh(success_id, success_at, RefreshCounts(7, 8, 9))
        stdout = io.StringIO()
        with (
            patch("app.score_refresh.get_json", side_effect=RuntimeError("score-probe-failure")),
            patch("urllib.request.urlopen", side_effect=AssertionError("network")),
            patch("load_league.download_league", side_effect=AssertionError("download_league")) as download,
            patch("load_league.load", side_effect=AssertionError("load")) as full_load,
            redirect_stdout(stdout),
        ):
            code = refresh_scores.run(now=NOW)
        self.assertEqual(code, 1)
        download.assert_not_called()
        full_load.assert_not_called()
        printed = stdout.getvalue()
        self.assertIn("Score refresh failure", printed)
        self.assertIn("score-probe-failure", printed)
        self.assertEqual(self._row(920000191)[:3], ("SCHEDULED", None, None))
        with Session(engine) as session:
            success = session.get(DataRefresh, success_id)
            self.assertIsNotNone(success)
            assert success is not None
            self.assertEqual(success.status, "success")
            self.assertEqual(success.job, "schedule")
            self.assertEqual((success.teams_count, success.games_count, success.scores_count), (7, 8, 9))
            self.assertEqual(_instant(success.finished_at), success_at)
            failure = session.scalars(select(DataRefresh).where(DataRefresh.id > success_id).order_by(DataRefresh.id.desc())).first()
        self.assertIsNotNone(failure)
        assert failure is not None
        self.assertEqual(failure.job, "schedule")
        self.assertEqual(failure.status, "failure")
        self.assertIn("score-probe-failure", failure.error or "")

    def test_scores_is_not_an_allowed_job_value(self) -> None:
        with self.assertRaises(IntegrityError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        INSERT INTO data_refresh (job, started_at, status)
                        VALUES ('scores', :started, 'running')
                        """
                    ),
                    {"started": NOW},
                )

    def test_command_does_not_call_the_full_download(self) -> None:
        banned = {"download_league", "capture_live", "replace_ecnl_standings", "ZipLookup", "load", "_discover_pages", "_fetch_text"}
        for path in (Path(refresh_scores.__file__), Path(refresh_scores.__file__).resolve().parent / "app" / "score_refresh.py"):
            tree = ast.parse(path.read_text())
            used: set[str] = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    for alias in node.names:
                        used.add(alias.name)
                elif isinstance(node, ast.Call):
                    func = node.func
                    if isinstance(func, ast.Name):
                        used.add(func.id)
                    elif isinstance(func, ast.Attribute):
                        used.add(func.attr)
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            self.assertNotIn("theecnl.com", arg.value)
                            self.assertNotIn("zippopotam", arg.value)
            self.assertTrue(banned.isdisjoint(used), sorted(banned & used))

    def test_main_calls_run(self) -> None:
        with patch("refresh_scores.run", return_value=0) as run:
            self.assertEqual(refresh_scores.main(), 0)
        run.assert_called_once_with()


def _match(match_id: int, home: int, away: int, active: int = 1) -> dict:
    return {
        "matchID": match_id,
        "flagText": "Box Score",
        "hometeamscore": home,
        "awayteamscore": away,
        "isactive": active,
        "hometeamID": 1,
        "awayteamID": 2,
    }


def _replaced(row, status: str, home_score: int | None, away_score: int | None):
    values = list(row)
    values[0] = status
    values[1] = home_score
    values[2] = away_score
    return tuple(values)
