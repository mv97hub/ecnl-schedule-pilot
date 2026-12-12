from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.clubs import public_club_keys
from app.database import engine, get_session
from app.ingestion.normalizer import public_competition_kind, public_venue_type
from app.logos import club_logos
from app.models import ScheduleGame as Game, ScheduleTeam as Team
from app.schemas import OpponentOut, ScheduleGameOut, ScheduleResponse, TeamOut, TeamRecordSummary
from app.standings import conference_rank, league_key, league_tiers, normalize_gender, public_league, short_conference
from app.team_catalog import (
    CatalogKey,
    encode_team_catalog,
    get_catalog,
    latest_schedule_success,
    note_schedule_finish,
    store_catalog,
)

router = APIRouter()

EASTERN = ZoneInfo("America/New_York")
AGE_GROUPS = {"U13", "U14", "U15", "U16", "U17", "U18/19"}
MLS_AGE_GROUPS = {"U13", "U14", "U15", "U16", "U17", "U19"}
FILTERS = {"all", "home", "away"}
MAX_TEAM_IDS = 100


def parse_team_ids(raw: str | None, *, limit: int, field: str = "ids") -> list[int]:
    """Comma-separated team ids, de-duplicated, in request order.

    A missing or blank value is an empty list. Non-integers and lists over
    `limit` are 400.
    """

    if raw is None or not str(raw).strip():
        return []
    found: list[int] = []
    seen: set[int] = set()
    for piece in str(raw).split(","):
        text = piece.strip()
        if not text:
            continue
        if not text.isdigit():
            raise HTTPException(status_code=400, detail=f"{field} must be comma-separated integers")
        value = int(text)
        if value < 1 or value > 2_147_483_647:
            raise HTTPException(status_code=400, detail=f"{field} must be comma-separated integers")
        if value in seen:
            continue
        seen.add(value)
        found.append(value)
    if len(found) > limit:
        raise HTTPException(status_code=400, detail=f"{field} accepts at most {limit} ids")
    return found


def _contains(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _gender(value: str) -> str:
    try:
        return normalize_gender(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _load_teams(
    session: Session,
    *,
    chosen: str | None,
    q: str | None,
    age_group: str | None,
    requested: list[int],
    league: str | None,
) -> list[TeamOut]:
    statement = select(Team)
    if chosen is not None:
        statement = statement.where(Team.gender == chosen)
    if q and q.strip():
        statement = statement.where(Team.name.ilike(_contains(q.strip()), escape="\\"))
    if age_group is not None:
        statement = statement.where(Team.age_group == age_group)
    if requested:
        statement = statement.where(Team.id.in_(requested))
    else:
        statement = statement.where(Team.tier.in_(league_tiers(league)))
    statement = statement.order_by(Team.age_group, Team.name, Team.id)
    teams = list(session.scalars(statement).all())
    if requested:
        by_id = {team.id: team for team in teams}
        teams = [by_id[team_id] for team_id in requested if team_id in by_id]
    logos = club_logos(session, teams)
    keys = public_club_keys(session, teams)
    return [
        TeamOut(
            id=team.id,
            name=team.name,
            age_group=team.age_group,
            tier=team.tier,
            conference=team.conference,
            city=team.city,
            state=team.state,
            gender="girls" if team.gender == "girls" else "boys",
            club_id=team.club_id,
            club_key=keys.get(team.id),
            logo_url=logos.get(team.id),
            league=public_league(team.tier),
        )
        for team in teams
    ]


def _catalog_key(
    chosen: str | None,
    league: str,
    age_group: str | None,
    requested: list[int],
    q: str | None,
) -> CatalogKey | None:
    """The picker catalog key, or None for a search or an id lookup.

    Omitted gender is boys, and omitted league is already normalized to ecnl,
    so those requests share one catalog. `q` and `ids` are not the full list.
    """

    if requested or (q and q.strip()) or chosen is None:
        return None
    return CatalogKey(gender=chosen, league=league, age_group=age_group or "")


@router.get("/teams", response_model=list[TeamOut])
def list_teams(
    q: Annotated[str | None, Query(description="Case-insensitive substring of the team name")] = None,
    age_group: Annotated[str | None, Query(description="U13, U14, U15, U16, U17, or U18/19")] = None,
    gender: Annotated[str | None, Query(description="boys or girls. Defaults to boys unless ids is set.")] = None,
    ids: Annotated[str | None, Query(description="Comma-separated team ids, for example 53,108")] = None,
    league: Annotated[str | None, Query(description="ecnl or mls-next. Omitted stays on ECNL and ECNL-RL.")] = None,
) -> Response:
    try:
        chosen_league = league_key(league)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    ages = MLS_AGE_GROUPS if chosen_league == "mls-next" else AGE_GROUPS
    if age_group is not None and age_group not in ages:
        detail = (
            "age_group must be U13, U14, U15, U16, U17, or U19"
            if chosen_league == "mls-next"
            else "age_group must be U13, U14, U15, U16, U17, or U18/19"
        )
        raise HTTPException(status_code=400, detail=detail)
    requested = parse_team_ids(ids, limit=MAX_TEAM_IDS)
    chosen: str | None
    if gender is not None and gender.strip():
        chosen = _gender(gender)
    elif requested:
        chosen = None
    else:
        chosen = "boys"

    key = _catalog_key(chosen, chosen_league, age_group, requested, q)
    if key is not None:
        cached = get_catalog(key)
        if cached is not None:
            return Response(content=cached, media_type="application/json")

    with Session(engine) as session:
        teams = _load_teams(session, chosen=chosen, q=q, age_group=age_group, requested=requested, league=league)
        finish = latest_schedule_success(session) if key is not None else None
    body = encode_team_catalog(teams)
    if key is not None:
        store_catalog(key, body)
        note_schedule_finish(finish)
    return Response(content=body, media_type="application/json")


def _marker(goals_for: int, goals_against: int) -> str:
    if goals_for > goals_against:
        return "W"
    if goals_for < goals_against:
        return "L"
    return "D"


def _record(wins: int, losses: int, draws: int) -> str:
    return f"{wins}-{losses}-{draws}"


@router.get("/teams/{team_id}/schedule", response_model=ScheduleResponse)
def team_schedule(
    team_id: int,
    session: Annotated[Session, Depends(get_session)],
    filter: str = Query(default="all"),
) -> ScheduleResponse:
    if filter not in FILTERS:
        raise HTTPException(status_code=400, detail="filter must be one of: all, home, away")

    team = session.get(Team, team_id)
    if team is None or (team.gender or "boys") not in {"boys", "girls"}:
        raise HTTPException(status_code=404, detail="Team not found")

    games = session.scalars(
        select(Game)
        .options(selectinload(Game.home_team), selectinload(Game.away_team))
        .where(or_(Game.home_team_id == team_id, Game.away_team_id == team_id))
        .order_by(Game.starts_at, Game.id)
    ).all()

    overall = {"wins": 0, "losses": 0, "draws": 0}
    conference = {"wins": 0, "losses": 0, "draws": 0, "gf": 0, "ga": 0}
    opponents = [game.away_team if game.home_team_id == team_id else game.home_team for game in games]
    logos = club_logos(session, [team, *opponents])
    schedule: list[ScheduleGameOut] = []
    for game in games:
        home = game.home_team_id == team_id
        side = "home" if home else "away"
        opponent = game.away_team if home else game.home_team
        goals_for = game.home_score if home else game.away_score
        goals_against = game.away_score if home else game.home_score
        completed = game.status == "COMPLETED" and goals_for is not None and goals_against is not None
        team_result = _marker(goals_for, goals_against) if completed else None
        if completed and team_result is not None and goals_for is not None and goals_against is not None:
            overall[{"W": "wins", "D": "draws", "L": "losses"}[team_result]] += 1
            if game.is_conference_game:
                conference[{"W": "wins", "D": "draws", "L": "losses"}[team_result]] += 1
                conference["gf"] += goals_for or 0
                conference["ga"] += goals_against or 0
        venue_type = public_venue_type(game.is_conference_game, game.event, side)
        if filter == "home" and not home:
            continue
        if filter == "away" and home:
            continue
        zone_name = game.timezone or "America/New_York"
        try:
            zone = ZoneInfo(zone_name)
        except Exception:
            zone = EASTERN
            zone_name = "America/New_York"
        schedule.append(
            ScheduleGameOut(
                id=game.id,
                starts_at=game.starts_at.astimezone(zone),
                opponent=OpponentOut(id=opponent.id, name=opponent.name, logo_url=logos.get(opponent.id)),
                side=side,
                venue_name=game.venue_name,
                city=game.city,
                state=game.state,
                field_name=(game.field_name or "").strip() or None,
                timezone=zone_name,
                event=game.event,
                status=game.status if game.status in {"SCHEDULED", "COMPLETED", "POSTPONED", "CANCELLED"} else "SCHEDULED",
                home_score=game.home_score,
                away_score=game.away_score,
                is_conference_game=game.is_conference_game,
                competition_kind=public_competition_kind(game.is_conference_game, game.competition_kind),  # type: ignore[arg-type]
                venue_type=venue_type,  # type: ignore[arg-type]
                team_result=team_result,
            )
        )

    played = conference["wins"] + conference["losses"] + conference["draws"]
    points = conference["wins"] * 3 + conference["draws"]
    return ScheduleResponse(
        team_record_summary=TeamRecordSummary(
            overall_record=_record(overall["wins"], overall["losses"], overall["draws"]),
            conference_record=_record(conference["wins"], conference["losses"], conference["draws"]),
            goals_for=conference["gf"],
            goals_against=conference["ga"],
            ppg=round(points / played, 2) if played else 0.0,
            conference_rank=conference_rank(session, team),
            conference=short_conference(team.conference),
        ),
        logo_url=logos.get(team.id),
        club_id=team.club_id,
        games=schedule,
    )
