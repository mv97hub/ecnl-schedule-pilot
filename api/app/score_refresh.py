"""Update status and scores for games kicking off today.

Conference flights come from stored `team_event` rows. National events come
from `league_event` when the catalog dates cover today. This module does not
insert teams or games, and it does not call `load()`, `download_league`,
theecnl.com, zip lookup, `capture_live`, or `replace_ecnl_standings`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.database import engine
from app.ingestion.national_events import flights_from_schedule
from app.mls_next import refresh_mls_scores
from app.models import LeagueEvent, ScheduleGame, ScheduleTeam, TeamEvent
from app.refresh import RefreshCounts, complete_refresh, fail_refresh, open_refresh, public_error
from load_league import API, get_json, official_result

EASTERN = ZoneInfo("America/New_York")
_WINDOW = timedelta(days=2)


@dataclass(frozen=True, order=True)
class FlightKey:
    event_id: int
    flight_id: int


@dataclass(frozen=True, order=True)
class StandingsLookup:
    event_id: int
    gender: str


@dataclass
class ScorePlan:
    game_ids: tuple[int, ...]
    flights: set[FlightKey]
    standings: tuple[StandingsLookup, ...]
    unstored: tuple[tuple[int, int | None], ...]


def as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def zone_for(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "America/New_York")
    except Exception:
        return EASTERN


def is_score_candidate(starts_at: datetime, timezone_name: str | None, now: datetime) -> bool:
    """True when the kickoff's local date is today.

    Today is the calendar date of `now` in the game's timezone. A missing or
    unknown timezone uses America/New_York. The set includes a kickoff later
    today and a row that is still SCHEDULED after an earlier kickoff on that
    same local day.
    """

    zone = zone_for(timezone_name)
    kickoff = as_utc(starts_at).astimezone(zone)
    current = as_utc(now).astimezone(zone)
    return kickoff.date() == current.date()


def catalog_covers(start: date | None, end: date | None, days: set[date]) -> bool:
    """True when the stored start and end dates include one of `days`."""

    if start is None or end is None or not days:
        return False
    return any(start <= day <= end for day in days)


def schedule_url(event_id: int, flight_id: int) -> str:
    return f"{API}/Event/get-schedules-by-flight/{event_id}/{flight_id}/0"


def standings_url(event_id: int) -> str:
    return f"{API}/Event/get-event-schedule-or-standings/{event_id}"


def games_for_score_refresh(session: Session, now: datetime) -> list[ScheduleGame]:
    moment = as_utc(now)
    rows = session.scalars(
        select(ScheduleGame)
        .options(selectinload(ScheduleGame.home_team), selectinload(ScheduleGame.away_team))
        .where(ScheduleGame.starts_at >= moment - _WINDOW, ScheduleGame.starts_at < moment + _WINDOW)
    ).all()
    return [game for game in rows if is_score_candidate(game.starts_at, game.timezone, moment)]


def _linked(row: TeamEvent, team: ScheduleTeam) -> bool:
    if row.team_id is not None and row.team_id == team.id:
        return True
    return team.source_id is not None and row.source_team_id == team.source_id


def _league_flights(team: ScheduleTeam, rows: list[TeamEvent]) -> set[FlightKey]:
    keys: set[FlightKey] = set()
    for row in rows:
        if row.kind.casefold() != "league" or not _linked(row, team):
            continue
        keys.add(FlightKey(int(row.event_id), int(row.flight_id)))
    return keys


def _conference_flights(game: ScheduleGame, rows: list[TeamEvent]) -> set[FlightKey]:
    """League flights stored for the clubs in a conference game.

    A shared flight is the one that contains the match. Extra league flights
    stored for only one club are not requested. Showcase rows are not
    conference flights. A game with no stored league flight contributes nothing.
    """

    if not game.is_conference_game and game.competition_kind != "conference":
        return set()
    home = _league_flights(game.home_team, rows)
    away = _league_flights(game.away_team, rows)
    if home and away:
        shared = home & away
        if shared:
            return shared
        return home | away
    return home | away


def _relevant_dates(games: list[ScheduleGame], now: datetime) -> set[date]:
    moment = as_utc(now)
    days = {moment.astimezone(EASTERN).date()}
    for game in games:
        zone = zone_for(game.timezone)
        days.add(as_utc(game.starts_at).astimezone(zone).date())
    return days


def _team_events_for(session: Session, games: list[ScheduleGame]) -> list[TeamEvent]:
    team_ids: set[int] = set()
    source_ids: set[int] = set()
    for game in games:
        for team in (game.home_team, game.away_team):
            team_ids.add(team.id)
            if team.source_id is not None:
                source_ids.add(team.source_id)
    clauses = []
    if team_ids:
        clauses.append(TeamEvent.team_id.in_(team_ids))
    if source_ids:
        clauses.append(TeamEvent.source_team_id.in_(source_ids))
    if not clauses:
        return []
    return list(session.scalars(select(TeamEvent).where(or_(*clauses))).all())


def _has_stored_flight(game: ScheduleGame, rows: list[TeamEvent], covering_ids: set[int]) -> bool:
    if _conference_flights(game, rows):
        return True
    for team in (game.home_team, game.away_team):
        for row in rows:
            if _linked(row, team) and int(row.event_id) in covering_ids:
                return True
    return False


def build_plan(session: Session, now: datetime) -> ScorePlan:
    """Choose the flights to read. Does not call the network or insert rows."""

    games = games_for_score_refresh(session, now)
    team_rows = _team_events_for(session, games)
    days = _relevant_dates(games, now)
    covering = [
        event
        for event in session.scalars(select(LeagueEvent).where(LeagueEvent.source_event_id.is_not(None))).all()
        if catalog_covers(event.start_date, event.end_date, days)
    ]
    covering_ids = {int(event.source_event_id) for event in covering if event.source_event_id is not None}
    stored: dict[int, set[int]] = {event_id: set() for event_id in covering_ids}
    if covering_ids:
        pairs = session.execute(
            select(TeamEvent.event_id, TeamEvent.flight_id).where(TeamEvent.event_id.in_(covering_ids)).distinct()
        ).all()
        for event_id, flight_id in pairs:
            stored[int(event_id)].add(int(flight_id))

    flights: set[FlightKey] = set()
    lookups: list[StandingsLookup] = []
    for event in covering:
        event_id = int(event.source_event_id)
        known = stored.get(event_id) or set()
        if known:
            flights.update(FlightKey(event_id, flight_id) for flight_id in known)
            continue
        gender = event.gender if event.gender in {"boys", "girls"} else "boys"
        lookups.append(StandingsLookup(event_id, gender))

    for game in games:
        flights.update(_conference_flights(game, team_rows))

    unstored: list[tuple[int, int | None]] = []
    for game in games:
        if _has_stored_flight(game, team_rows, covering_ids):
            continue
        unstored.append((int(game.id), int(game.source_id) if game.source_id is not None else None))

    return ScorePlan(
        game_ids=tuple(int(game.id) for game in games),
        flights=flights,
        standings=tuple(sorted(lookups)),
        unstored=tuple(unstored),
    )


def _discover_missing_flights(plan: ScorePlan) -> int:
    """Call get-event-schedule-or-standings only for events with no stored flights."""

    lookups = 0
    for lookup in plan.standings:
        payload = get_json(standings_url(lookup.event_id))
        lookups += 1
        if not isinstance(payload, dict):
            raise RuntimeError(f"schedule payload was not an object for {lookup.event_id}")
        for flight in flights_from_schedule(payload, lookup.gender, lookup.event_id):
            plan.flights.add(FlightKey(lookup.event_id, int(flight["id"])))
    return lookups


def fetch_flight_matches(flights: list[FlightKey]) -> dict[int, dict]:
    """One get-schedules-by-flight call per distinct flight. Keyed by matchID."""

    matches: dict[int, dict] = {}
    for flight in flights:
        payload = get_json(schedule_url(flight.event_id, flight.flight_id))
        if not isinstance(payload, list):
            print(f"Score flight skipped event={flight.event_id} flight={flight.flight_id}", flush=True)
            continue
        for row in payload:
            if not isinstance(row, dict) or row.get("isactive") == 0:
                continue
            try:
                match_id = int(row["matchID"])
            except (KeyError, TypeError, ValueError):
                continue
            matches[match_id] = row
    return matches


def apply_score_updates(session: Session, game_ids: tuple[int, ...], matches: dict[int, dict]) -> int:
    """Write status, home_score, and away_score for selected games. Nothing else."""

    if not game_ids:
        return 0
    games = session.scalars(select(ScheduleGame).where(ScheduleGame.id.in_(game_ids))).all()
    updated = 0
    for game in games:
        if game.source_id is None:
            continue
        match = matches.get(int(game.source_id))
        if match is None:
            continue
        status, home_score, away_score = official_result(match)
        if game.status == status and game.home_score == home_score and game.away_score == away_score:
            continue
        game.status = status
        game.home_score = home_score
        game.away_score = away_score
        updated += 1
    return updated


def _skipped(plan: ScorePlan, matches: dict[int, dict]) -> int:
    skipped = 0
    for _game_id, source_id in plan.unstored:
        if source_id is not None and source_id in matches:
            continue
        skipped += 1
    return skipped


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def run(now: datetime | None = None) -> int:
    """Refresh today's scores in place. `data_refresh.job` stays `schedule`."""

    started = datetime.now(UTC)
    moment = started if now is None else as_utc(now)
    print(f"Score refresh start {_stamp(started)}", flush=True)
    run_id: int | None = None
    try:
        run_id = open_refresh(started, job="schedule")
        with Session(engine) as session:
            plan = build_plan(session, moment)
        lookups = _discover_missing_flights(plan)
        matches = fetch_flight_matches(sorted(plan.flights))
        with Session(engine) as session:
            updated = apply_score_updates(session, plan.game_ids, matches)
            session.commit()
        print("MLS NEXT scores started", flush=True)
        try:
            mls_scores = refresh_mls_scores()
            updated += mls_scores
            print(f"MLS NEXT score rows={mls_scores}", flush=True)
        except Exception as exc:
            print(f"MLS NEXT scores skipped {public_error(exc)}", flush=True)
        finished = datetime.now(UTC)
        complete_refresh(run_id, finished, RefreshCounts(teams=0, games=0, scores=updated))
        print(
            f"candidates={len(plan.game_ids)} flights={len(plan.flights)} "
            f"standings_lookups={lookups} skipped={_skipped(plan, matches)} scores={updated}",
            flush=True,
        )
        print(f"Score refresh success {_stamp(finished)}", flush=True)
        return 0
    except Exception as exc:
        finished = datetime.now(UTC)
        message = public_error(exc)
        if run_id is not None:
            try:
                fail_refresh(run_id, finished, message)
            except Exception as record_exc:
                print(f"Score refresh failure {_stamp(finished)} {public_error(record_exc)}", flush=True)
        print(f"Score refresh failure {_stamp(finished)} {message}", flush=True)
        return 1
