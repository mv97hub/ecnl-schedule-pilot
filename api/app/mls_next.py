"""MLS NEXT and Academy Division from the Kitman standings JSON.

The schedule file at `/data/schedule/` is not read. It lags the standings file
and has no brackets. Modular 11 is not read. A failure here must not fail the
ECNL refresh. Callers catch it.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import UTC, datetime

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.database import engine, ensure_mls_columns
from app.models import Club, ConferenceStanding, ScheduleGame, ScheduleTeam

SOURCE = "mls-assist"
STANDINGS_URL = "https://mls-assist.theintelligenceplatform.com/data/standings/{key}.json"
# Keys published in the mlssoccer.com iframes. Not showcase event ids.
COMPETITIONS = (
    ("mls-next-league-26-27", "MLS-NEXT"),
    ("mls-next-2-academy-division-26-27", "MLS-NEXT-2"),
)
AGES = {"U13", "U14", "U15", "U16", "U17", "U19"}


def fetch_standings(key: str) -> dict | None:
    """One standings document. HTML, including a 200 shell for a missing key, is ignored."""

    url = STANDINGS_URL.format(key=key)
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "ecnl-schedule-pilot"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read()
    except (urllib.error.URLError, TimeoutError):
        return None
    if not raw.startswith(b"{"):
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def _text(value: object, limit: int = 160) -> str:
    return " ".join(str(value or "").split())[:limit]


def _int(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _float(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _gender(value: object) -> str | None:
    text = str(value or "").strip().casefold()
    if text == "male":
        return "boys"
    if text == "female":
        return "girls"
    return None


def _age_from_name(name: object) -> str | None:
    text = _text(name, 16).upper()
    if text in AGES:
        return text
    if text == "U17B":
        return "U17"
    return None


def _flex(name: object) -> bool:
    return "flex" in str(name or "").casefold()


def _number(values: dict, key: str) -> float | None:
    if not isinstance(values, dict):
        return None
    return _float(values.get(key))


def parse_standings(payload: dict, tier: str) -> dict:
    """Teams from brackets, conference games by squad id, Flex only as an attach list."""

    season = payload.get("competition_season")
    if not isinstance(season, dict):
        raise RuntimeError("MLS NEXT standings have no competition_season")
    ages = {
        int(row["id"]): _text(row.get("name"), 16).upper()
        for row in season.get("age_groups") or []
        if isinstance(row, dict) and _int(row.get("id")) is not None and _text(row.get("name"), 16).upper() in AGES
    }
    organisations = {
        int(row["id"]): row
        for row in season.get("organisations") or []
        if isinstance(row, dict) and _int(row.get("id")) is not None
    }
    locations = {
        int(row["id"]): _text(row.get("name"), 160) or "TBD"
        for row in season.get("event_locations") or []
        if isinstance(row, dict) and _int(row.get("id")) is not None
    }
    competition_names = {
        int(row["id"]): _text(row.get("name"), 80)
        for row in season.get("competitions") or []
        if isinstance(row, dict) and _int(row.get("id")) is not None
    }
    clubs: dict[int, dict] = {}
    teams: dict[int, dict] = {}
    tables: list[dict] = []
    for stage in season.get("competition_season_stages") or []:
        if not isinstance(stage, dict) or _flex(stage.get("name")):
            continue
        for bracket in stage.get("competition_brackets") or []:
            if not isinstance(bracket, dict):
                continue
            gender = _gender(bracket.get("gender"))
            age = ages.get(_int(bracket.get("age_group_id")) or -1)
            conference = _text(bracket.get("name"), 120)
            if gender is None or age is None or not conference:
                continue
            for index, row in enumerate(bracket.get("standings") or [], start=1):
                if not isinstance(row, dict):
                    continue
                squad_id = _int(row.get("squad_id"))
                org_id = _int(row.get("organisation_id"))
                if squad_id is None or org_id is None or org_id not in organisations:
                    continue
                org = organisations[org_id]
                name = _text(row.get("name") or org.get("name"), 160)
                if not name:
                    continue
                clubs[org_id] = {
                    "source_club_id": org_id,
                    "name": _text(org.get("name"), 160) or name,
                    "logo_url": _text(org.get("logo_url") or row.get("logo_url"), 400) or None,
                }
                position = _int(row.get("position")) or index
                values = row.get("tiebreaker_values") if isinstance(row.get("tiebreaker_values"), dict) else {}
                teams[squad_id] = {
                    "external_id": squad_id,
                    "name": name,
                    "age_group": age,
                    "tier": tier,
                    "conference": conference,
                    "gender": gender,
                    "source_club_id": org_id,
                    "city": "",
                    "state": "",
                }
                tables.append(
                    {
                        "squad_id": squad_id,
                        "conference": conference,
                        "tier": tier,
                        "gender": gender,
                        "age_group": age,
                        "team_name": name,
                        "table_rank": position,
                        "values": values,
                    }
                )
    conference_games: list[dict] = []
    flex_games: list[dict] = []
    for event in season.get("events") or []:
        if not isinstance(event, dict):
            continue
        event_id = _int(event.get("id"))
        if event_id is None:
            continue
        competition = competition_names.get(_int(event.get("competition_id")) or -1, "")
        kind = "flex" if _flex(competition) else "conference"
        home_squad = _int(event.get("home_squad_id"))
        away_squad = _int(event.get("away_squad_id"))
        home_age = _age_from_name(event.get("home_squad_name"))
        away_age = _age_from_name(event.get("away_squad_name"))
        age = home_age if home_age == away_age else None
        special = _text(event.get("home_squad_name"), 16).upper() == "U17B" or _text(event.get("away_squad_name"), 16).upper() == "U17B"
        location_id = _int(event.get("event_location_id"))
        parsed = {
            "external_id": event_id,
            "home_squad_id": home_squad,
            "away_squad_id": away_squad,
            "home_club_id": _int(event.get("home_organisation_id")),
            "away_club_id": _int(event.get("away_organisation_id")),
            "age_group": age,
            "attach_only": special or kind == "flex",
            "starts_at": _text(event.get("start_time"), 40),
            "timezone": _text(event.get("local_timezone"), 64) or "America/New_York",
            "venue_name": locations.get(location_id, "TBD") if location_id is not None else "TBD",
            "completed": bool(event.get("completed")),
            "home_score": _int(event.get("home_score")),
            "away_score": _int(event.get("away_score")),
            "home_penalty_score": _int(event.get("home_penalty_shootout_score")),
            "away_penalty_score": _int(event.get("away_penalty_shootout_score")),
        }
        if not parsed["starts_at"]:
            continue
        if kind == "flex":
            flex_games.append(parsed)
        elif not special:
            conference_games.append(parsed)
        else:
            flex_games.append(parsed)
    return {
        "tier": tier,
        "clubs": list(clubs.values()),
        "teams": list(teams.values()),
        "tables": tables,
        "conference_games": conference_games,
        "flex_games": flex_games,
    }


def _next_club_id(session: Session) -> int:
    session.execute(
        text(
            """
            SELECT setval(
                'club_internal_id_seq',
                GREATEST((SELECT COALESCE(MAX(id), 1) FROM club), 1)
            )
            """
        )
    )
    value = session.execute(text("SELECT nextval('club_internal_id_seq')")).scalar_one()
    return int(value)


def _upsert_clubs(session: Session, clubs: list[dict]) -> dict[int, Club]:
    found: dict[int, Club] = {}
    for row in clubs:
        source_id = int(row["source_club_id"])
        club = session.scalar(select(Club).where(Club.source == SOURCE, Club.source_club_id == source_id))
        if club is None:
            club = Club(
                id=_next_club_id(session),
                name=row["name"],
                source=SOURCE,
                source_club_id=source_id,
                logo_url=row.get("logo_url"),
            )
            session.add(club)
            session.flush()
        else:
            club.name = row["name"]
            club.logo_url = row.get("logo_url")
        found[source_id] = club
    return found


def _standing_numbers(values: dict, rank: int) -> dict[str, int | float]:
    played = int(_number(values, "matches_played") or 0)
    wins = int(_number(values, "won_penalty_shootout") or 0)
    losses = int(_number(values, "loss_penalty_shootout") or 0)
    draws = int(_number(values, "tie_penalty_shootout") or 0)
    points = int(_number(values, "points_penalty_shootout") or 0)
    per_match = _number(values, "goal_differential_per_match")
    goals_for_rate = _number(values, "goals_for_per_match")
    goals_against_rate = _number(values, "goals_against_per_match")
    goal_diff = int(round(per_match * played)) if per_match is not None else 0
    goals_for = int(round(goals_for_rate * played)) if goals_for_rate is not None else 0
    goals_against = int(round(goals_against_rate * played)) if goals_against_rate is not None else 0
    return {
        "games_played": played,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "goals_for": goals_for,
        "goals_against": goals_against,
        "goal_diff": goal_diff,
        "points": points,
        "points_per_game": (points / played) if played else 0.0,
        "table_rank": rank,
    }


def _squads(teams: list[ScheduleTeam]) -> dict[tuple[int, str, str, str], list[ScheduleTeam]]:
    grouped: dict[tuple[int, str, str, str], list[ScheduleTeam]] = {}
    for team in teams:
        if team.club_id is None:
            continue
        key = (int(team.club_id), team.age_group, team.gender or "boys", team.tier)
        grouped.setdefault(key, []).append(team)
    return grouped


def _one_squad(
    grouped: dict[tuple[int, str, str, str], list[ScheduleTeam]],
    club_id: int | None,
    age: str | None,
    gender: str,
    tier: str,
) -> ScheduleTeam | None:
    if club_id is None or age is None:
        return None
    matches = grouped.get((club_id, age, gender, tier), [])
    if len(matches) == 1:
        return matches[0]
    return None


def _status(game: dict) -> tuple[str, int | None, int | None]:
    home = game.get("home_score")
    away = game.get("away_score")
    if game.get("completed") and home is not None and away is not None:
        return "COMPLETED", int(home), int(away)
    return "SCHEDULED", None, None


def _remember_game(session: Session, row: dict, home: ScheduleTeam, away: ScheduleTeam) -> bool:
    if home.id is None or away.id is None or home.age_group != away.age_group:
        return False
    if (home.gender or "boys") != (away.gender or "boys"):
        return False
    external_id = int(row["external_id"])
    game = session.scalar(select(ScheduleGame).where(ScheduleGame.source == SOURCE, ScheduleGame.external_id == external_id))
    status, home_score, away_score = _status(row)
    starts = datetime.fromisoformat(row["starts_at"].replace("Z", "+00:00"))
    conference = not row.get("attach_only")
    if game is None:
        game = ScheduleGame(
            home_team_id=home.id,
            away_team_id=away.id,
            starts_at=starts,
            venue_name=(row.get("venue_name") or "TBD")[:160],
            city="",
            state="",
            timezone=(row.get("timezone") or "America/New_York")[:64],
            status=status,
            home_score=home_score,
            away_score=away_score,
            is_conference_game=conference,
            competition_kind="conference" if conference else "tournament",
            source=SOURCE,
            external_id=external_id,
            home_penalty_score=row.get("home_penalty_score"),
            away_penalty_score=row.get("away_penalty_score"),
        )
        session.add(game)
        return True
    game.home_team_id = home.id
    game.away_team_id = away.id
    game.starts_at = starts
    game.venue_name = (row.get("venue_name") or "TBD")[:160]
    game.timezone = (row.get("timezone") or "America/New_York")[:64]
    game.status = status
    game.home_score = home_score
    game.away_score = away_score
    game.is_conference_game = conference
    game.competition_kind = "conference" if conference else "tournament"
    game.home_penalty_score = row.get("home_penalty_score")
    game.away_penalty_score = row.get("away_penalty_score")
    return True


def upsert_parsed(parsed: dict, *, scores_only: bool = False) -> dict[str, int]:
    """Write one competition. Flex never creates a team and never enters the table."""

    ensure_mls_columns()
    tier = parsed["tier"]
    written = {"clubs": 0, "teams": 0, "games": 0, "scores": 0, "standings": 0, "skipped": 0}
    with Session(engine) as session:
        if scores_only:
            for row in [*parsed["conference_games"], *parsed["flex_games"]]:
                game = session.scalar(
                    select(ScheduleGame).where(ScheduleGame.source == SOURCE, ScheduleGame.external_id == int(row["external_id"]))
                )
                if game is None:
                    continue
                status, home_score, away_score = _status(row)
                if (
                    game.status == status
                    and game.home_score == home_score
                    and game.away_score == away_score
                    and game.home_penalty_score == row.get("home_penalty_score")
                    and game.away_penalty_score == row.get("away_penalty_score")
                ):
                    continue
                game.status = status
                game.home_score = home_score
                game.away_score = away_score
                game.home_penalty_score = row.get("home_penalty_score")
                game.away_penalty_score = row.get("away_penalty_score")
                written["scores"] += 1
            session.commit()
            return written

        clubs = _upsert_clubs(session, parsed["clubs"])
        written["clubs"] = len(clubs)
        by_squad: dict[int, ScheduleTeam] = {}
        for row in parsed["teams"]:
            external_id = int(row["external_id"])
            team = session.scalar(select(ScheduleTeam).where(ScheduleTeam.source == SOURCE, ScheduleTeam.external_id == external_id))
            club = clubs.get(int(row["source_club_id"]))
            if team is None:
                team = ScheduleTeam(
                    name=row["name"],
                    age_group=row["age_group"],
                    tier=tier,
                    conference=row["conference"],
                    city="",
                    state="",
                    gender=row["gender"],
                    source=SOURCE,
                    external_id=external_id,
                    club_id=club.id if club is not None else None,
                )
                session.add(team)
                session.flush()
            else:
                team.name = row["name"]
                team.age_group = row["age_group"]
                team.tier = tier
                team.conference = row["conference"]
                team.gender = row["gender"]
                if club is not None:
                    team.club_id = club.id
            by_squad[external_id] = team
            written["teams"] += 1
        session.flush()
        for row in parsed["conference_games"]:
            home = by_squad.get(row["home_squad_id"]) if row.get("home_squad_id") is not None else None
            away = by_squad.get(row["away_squad_id"]) if row.get("away_squad_id") is not None else None
            if home is None or away is None:
                written["skipped"] += 1
                print(f"MLS NEXT game skipped match={row['external_id']}", flush=True)
                continue
            if _remember_game(session, row, home, away):
                written["games"] += 1
        stored = [team for team in by_squad.values() if team.id is not None]
        grouped = _squads(stored)
        internal_club = {source_id: club.id for source_id, club in clubs.items() if club.id is not None}
        for row in parsed["flex_games"]:
            home = by_squad.get(row["home_squad_id"]) if row.get("home_squad_id") is not None else None
            away = by_squad.get(row["away_squad_id"]) if row.get("away_squad_id") is not None else None
            if home is None:
                home = _one_squad(grouped, internal_club.get(row.get("home_club_id")), row.get("age_group"), "boys", tier)
            if away is None:
                away = _one_squad(grouped, internal_club.get(row.get("away_club_id")), row.get("age_group"), "boys", tier)
            if home is None or away is None:
                written["skipped"] += 1
                print(f"MLS NEXT game skipped match={row['external_id']}", flush=True)
                continue
            row = {**row, "attach_only": True}
            if _remember_game(session, row, home, away):
                written["games"] += 1
        session.execute(delete(ConferenceStanding).where(ConferenceStanding.tier == tier))
        now = datetime.now(UTC)
        used_names: set[tuple[str, str, str, str]] = set()
        for row in parsed["tables"]:
            team = by_squad.get(row["squad_id"])
            if team is None or team.id is None:
                continue
            numbers = _standing_numbers(row["values"], int(row["table_rank"]))
            team_name = row["team_name"][:160]
            identity = (row["conference"].casefold(), row["gender"], row["age_group"], team_name.casefold())
            if identity in used_names:
                team_name = f"{team_name} {row['squad_id']}"[:160]
                identity = (row["conference"].casefold(), row["gender"], row["age_group"], team_name.casefold())
            used_names.add(identity)
            session.add(
                ConferenceStanding(
                    conference=row["conference"][:80],
                    tier=tier,
                    gender=row["gender"],
                    age_group=row["age_group"],
                    team_name=team_name,
                    team_id=team.id,
                    updated_at=now,
                    **numbers,
                )
            )
            written["standings"] += 1
        session.commit()
    return written


def ingest_documents(documents: list[tuple[str, dict]]) -> dict[str, int]:
    """Upsert already-downloaded standings. Used by the jobs and the tests."""

    totals = {"clubs": 0, "teams": 0, "games": 0, "scores": 0, "standings": 0, "skipped": 0}
    for tier, payload in documents:
        counts = upsert_parsed(parse_standings(payload, tier))
        for key, value in counts.items():
            totals[key] += value
    return totals


def ingest_mls() -> dict[str, int]:
    """Download the two current standings files and upsert them. Does not touch ECNL rows."""

    documents: list[tuple[str, dict]] = []
    for key, tier in COMPETITIONS:
        payload = fetch_standings(key)
        if payload is None:
            raise RuntimeError(f"MLS NEXT standings missing for {key}")
        documents.append((tier, payload))
    return ingest_documents(documents)


def refresh_mls_scores() -> int:
    """Update scores on games that are already stored. Does not insert a team or a game."""

    updated = 0
    for key, tier in COMPETITIONS:
        payload = fetch_standings(key)
        if payload is None:
            raise RuntimeError(f"MLS NEXT standings missing for {key}")
        counts = upsert_parsed(parse_standings(payload, tier), scores_only=True)
        updated += counts["scores"]
    return updated
