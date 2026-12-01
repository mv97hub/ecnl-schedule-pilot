"""National showcase, tournament, and playoff games for the 2026-27 season.

Event ids are learned from the four public theecnl.com schedule pages and the
AthleteOne link on each feature page. Flights and scores then come from the
same AthleteOne JSON the conference download already uses. A failure here must
not fail the conference refresh. Callers catch that and continue.
"""

from __future__ import annotations

import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from load_league import (
    API,
    SEASON,
    ZipLookup,
    _float_field,
    _text,
    age_group,
    field_name_for,
    get_json,
    kickoff_iso,
    official_result,
    timezone_for,
)

EASTERN = ZoneInfo("America/New_York")
KIND_VALUES = ("showcase", "tournament", "playoff")
SCHEDULE_PAGES = (
    {
        "url": "https://theecnl.com/sports/ecnl-boys/schedule/2026-27",
        "org_id": 12,
        "gender": "boys",
        "tier": "ECNL",
    },
    {
        "url": "https://theecnl.com/sports/ecnl-girls/schedule/2026-27",
        "org_id": 9,
        "gender": "girls",
        "tier": "ECNL",
    },
    {
        "url": "https://theecnl.com/sports/ecnl-regional-league-boys/schedule/2026-27",
        "org_id": 16,
        "gender": "boys",
        "tier": "ECNL-RL",
    },
    {
        "url": "https://theecnl.com/sports/ecnl-regional-league-girls/schedule/2026-27",
        "org_id": 13,
        "gender": "girls",
        "tier": "ECNL-RL",
    },
)
ORG_TIER = {page["org_id"]: page["tier"] for page in SCHEDULE_PAGES}
_CONFERENCE_PREFIXES = ("ECNL Boys", "ECNL RL Boys", "ECNL Girls", "ECNL RL Girls")
_MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}
_PLAYOFF = re.compile(r"play[\s-]?offs?", re.IGNORECASE)
_TOURNAMENT = re.compile(r"\b(?:cup|classic|invitational|tournament)\b", re.IGNORECASE)
_EVENT_ID = re.compile(r"app\.athleteone\.com/public/event/(\d+)")
_MONTH_DAY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{1,2})\b")
_HTML_PAUSE_SECONDS = 0.3


def competition_kind(event_name: str, flight_name: str = "") -> str:
    """Playoff wins over tournament. Anything else on a national calendar is a showcase."""

    text = f"{event_name or ''} {flight_name or ''}"
    if _PLAYOFF.search(text):
        return "playoff"
    if _TOURNAMENT.search(text):
        return "tournament"
    return "showcase"


def national_event_text(event_name: str, flight_name: str) -> str:
    """Catalog name, plus the flight when the flight changes the kind."""

    catalog = " ".join((event_name or "").split())
    flight = " ".join((flight_name or "").split())
    if flight and flight.casefold() != catalog.casefold() and competition_kind(catalog, flight) != competition_kind(catalog):
        return f"{catalog} · {flight}"
    return catalog


def is_league_conference_name(name: str) -> bool:
    folded = " ".join((name or "").split())
    if "2026-27" not in folded:
        return False
    return any(folded.startswith(prefix) for prefix in _CONFERENCE_PREFIXES)


def should_skip_game_download(
    *,
    end_date: date | None,
    last_game_sync_at: datetime | None,
    full_pass: bool,
    today: date,
) -> bool:
    """Leave a finished national event in place unless this is a full pass.

    Conference events are not stored here, so this skip never applies to them.
    """

    if full_pass or last_game_sync_at is None or end_date is None:
        return False
    return end_date < today - timedelta(days=7)


def season_date(text: str, season_start_year: int = 2026) -> date | None:
    match = _MONTH_DAY.search(text or "")
    if match is None:
        return None
    month = _MONTHS[match.group(1)]
    day = int(match.group(2))
    year = season_start_year if month >= 8 else season_start_year + 1
    try:
        return date(year, month, day)
    except ValueError:
        return None


def feature_url(href: str | None) -> str | None:
    if not href:
        return None
    text = href.strip()
    if text.startswith("//"):
        text = f"https:{text}"
    elif text.startswith("/"):
        text = f"https://theecnl.com{text}"
    if "/feature/" not in text:
        return None
    return text.split("#", 1)[0].split("?", 1)[0]


def event_id_from_feature(html: str) -> int | None:
    match = _EVENT_ID.search(html or "")
    if match is None:
        return None
    return int(match.group(1))


def parse_schedule_page(html: str) -> list[dict] | None:
    """Sidearm game rows. None means the page is not a schedule we recognize."""

    if "sidearm-schedule-game" not in (html or ""):
        return None
    soup = BeautifulSoup(html, "html.parser")
    events: list[dict] = []
    for item in soup.select("li.sidearm-schedule-game"):
        name_node = item.select_one(".sidearm-schedule-game-opponent-name")
        if name_node is None:
            continue
        name = " ".join(name_node.get_text(" ", strip=True).split())
        if not name or is_league_conference_name(name):
            continue
        link = None
        for anchor in item.select("a[href]"):
            link = feature_url(anchor.get("href"))
            if link:
                break
        start = end = None
        date_node = item.select_one(".sidearm-schedule-game-opponent-date")
        if date_node is not None:
            spans = date_node.find_all("span")
            if spans:
                start = season_date(spans[0].get_text(" ", strip=True))
            end_node = date_node.select_one(".enddate")
            if end_node is not None:
                end = season_date(end_node.get_text(" ", strip=True))
        if end is None:
            end = start
        city = state = venue_name = None
        location = item.select_one(".sidearm-schedule-game-location")
        if location is not None:
            parts = [" ".join(span.get_text(" ", strip=True).split()) for span in location.find_all("span")]
            parts = [part for part in parts if part]
            if parts:
                city, state = _split_place(parts[0])
            if len(parts) > 1:
                venue_name = parts[1][:160]
        events.append(
            {
                "name": name[:200],
                "feature_url": link,
                "start_date": start,
                "end_date": end,
                "city": city,
                "state": state,
                "venue_name": venue_name,
            }
        )
    return events


def division_gender(division_name: str, fallback: str) -> str:
    label = (division_name or "").strip().upper()
    if label.startswith("G"):
        return "girls"
    if label.startswith("B"):
        return "boys"
    return fallback if fallback in {"boys", "girls"} else "boys"


def tier_from_name(name: str, fallback: str) -> str:
    folded = (name or "").casefold()
    if "ecnl-rl" in folded or "ecnl rl" in folded:
        return "ECNL-RL"
    if fallback in {"ECNL", "ECNL-RL"}:
        return fallback
    return "ECNL"


def flights_from_schedule(payload: dict, fallback_gender: str, event_id: int) -> list[dict]:
    flights: list[dict] = []
    for key, listed_gender in (("boysDivAndFlightList", "boys"), ("girlsDivAndFlightList", "girls")):
        for division in payload.get(key) or []:
            if not isinstance(division, dict):
                continue
            name = str(division.get("divisionName") or "")
            try:
                group = age_group(name)
            except RuntimeError:
                print(f"National division skipped event={event_id} division={name}", flush=True)
                continue
            gender = division_gender(name, listed_gender or fallback_gender)
            for flight in division.get("flightList") or []:
                if not isinstance(flight, dict) or not flight.get("flightID"):
                    continue
                flights.append(
                    {
                        "id": int(flight["flightID"]),
                        "name": str(flight.get("flightName") or ""),
                        "age_group": group,
                        "gender": gender,
                    }
                )
    return flights


def game_row_from_match(
    match: dict,
    *,
    catalog_name: str,
    flight_name: str,
    age: str,
    gender: str,
    fallback_tier: str,
    city: str,
    state: str,
    zip_code: str = "",
) -> dict | None:
    """One national game. Conference flag stays false even when the match type is Group Play."""

    if not match.get("gameDate"):
        return None
    home_name = str(match.get("homeTeam") or "")
    away_name = str(match.get("awayTeam") or "")
    kind = competition_kind(catalog_name, flight_name)
    state_code = state if len(state or "") == 2 else "NA"
    city_name = " ".join((city or "").split()) or "Unknown"
    zone = timezone_for(state_code if state_code != "NA" else "", zip_code)
    try:
        starts_at = kickoff_iso(str(match["gameDate"]), zone)
    except Exception as exc:
        print(f"National kickoff skipped match={match.get('matchID')} error={exc}", flush=True)
        return None
    status, home_score, away_score = official_result(match)
    return {
        "source_id": int(match["matchID"]),
        "home_source_id": int(match["hometeamID"]),
        "away_source_id": int(match["awayteamID"]),
        "home_club_id": _club_id(match.get("homeTeamClubID")),
        "away_club_id": _club_id(match.get("awayTeamClubID")),
        "home_name": home_name,
        "away_name": away_name,
        "home_tier": tier_from_name(home_name, fallback_tier),
        "away_tier": tier_from_name(away_name, fallback_tier),
        "age_group": age,
        "gender": gender,
        "starts_at": starts_at,
        "timezone": zone,
        "venue_name": (match.get("complex") or "TBD").strip() or "TBD",
        "city": city_name,
        "state": state_code,
        "event": national_event_text(catalog_name, flight_name),
        "status": status,
        "home_score": home_score,
        "away_score": away_score,
        "is_conference_game": False,
        "competition_kind": kind,
        "field_name": field_name_for(match.get("venue"), match.get("complex")),
        "venue_zip": zip_code or None,
        "venue_address": _text(match.get("address") if "address" in match else match.get("venueAddress")),
        "venue_lat": _float_field(match, "latitude", "lat", "venueLat"),
        "venue_lng": _float_field(match, "longitude", "lng", "venueLng"),
        "stream_link": _text(match.get("streamLink") or match.get("streamUrl") or match.get("broadcastUrl"), 400),
        "field_surface": _text(match.get("fieldSurface") or match.get("surface"), 80),
        "postponement_reason": _text(match.get("postponementReason") or match.get("postponeReason"), 240) if status == "POSTPONED" else None,
    }


def merge_national_games(games: list[dict], *, full_pass: bool = False) -> int:
    """Append national games onto a conference payload. Never raises for a bad page."""

    from app.database import SessionLocal
    from app.models import LeagueEvent
    from app.refresh import ensure_refresh_tables

    ensure_refresh_tables()
    added = 0
    with SessionLocal() as session:
        known = {
            row.feature_url: row.source_event_id
            for row in session.scalars(select(LeagueEvent)).all()
            if row.feature_url and row.source_event_id is not None
        }
        pages = _discover_pages(known)
        stored: list[LeagueEvent] = []
        for page in pages:
            for parsed in page["events"]:
                stored.append(
                    _upsert_catalog(
                        session,
                        org_id=page["org_id"],
                        gender=page["gender"],
                        parsed=parsed,
                        source_event_id=parsed.get("source_event_id"),
                    )
                )
        session.commit()
        for row in stored:
            session.refresh(row)
        seen = {int(game["source_id"]) for game in games if game.get("source_id") is not None}
        today = datetime.now(EASTERN).date()
        for row in stored:
            if row.source_event_id is None:
                print(f"National event has no AthleteOne id name={row.name}", flush=True)
                continue
            if should_skip_game_download(
                end_date=row.end_date,
                last_game_sync_at=row.last_game_sync_at,
                full_pass=full_pass,
                today=today,
            ):
                print(f"National event left in place id={row.source_event_id} name={row.name}", flush=True)
                continue
            try:
                rows, complete = _download_event_games(row)
            except Exception as exc:
                print(f"National event skipped id={row.source_event_id} error={exc}", flush=True)
                continue
            for game in rows:
                source_id = int(game["source_id"])
                if source_id in seen:
                    continue
                seen.add(source_id)
                games.append(game)
                added += 1
            if complete:
                row.last_game_sync_at = datetime.now(UTC)
        session.commit()
    print(f"National games added={added}", flush=True)
    return added


def _discover_pages(known_ids: dict[str, int]) -> list[dict]:
    pages: list[dict] = []
    for page in SCHEDULE_PAGES:
        url = page["url"]
        try:
            html = _fetch_text(url)
        except Exception as exc:
            print(f"National schedule page skipped url={url} error={exc}", flush=True)
            _pause()
            continue
        parsed = parse_schedule_page(html)
        _pause()
        if parsed is None:
            print(f"National schedule page skipped url={url} reason=unrecognized HTML", flush=True)
            continue
        events: list[dict] = []
        for item in parsed:
            event = dict(item)
            link = item.get("feature_url")
            event_id = known_ids.get(link) if link else None
            if link and event_id is None:
                try:
                    event_id = event_id_from_feature(_fetch_text(link))
                except Exception as exc:
                    print(f"National feature page skipped url={link} error={exc}", flush=True)
                    event_id = None
                _pause()
                if event_id is None:
                    print(f"National event has no AthleteOne id name={item['name']}", flush=True)
            event["source_event_id"] = event_id
            events.append(event)
        pages.append({**page, "events": events})
    return pages


def _download_event_games(event) -> tuple[list[dict], bool]:
    payload = get_json(f"{API}/Event/get-event-schedule-or-standings/{event.source_event_id}")
    if not isinstance(payload, dict):
        raise RuntimeError(f"schedule payload was not an object for {event.source_event_id}")
    flights = flights_from_schedule(payload, event.gender, int(event.source_event_id))
    complete = True
    collected: list[tuple[dict, dict]] = []

    def fetch(flight: dict) -> list[tuple[dict, dict]]:
        rows = get_json(f"{API}/Event/get-schedules-by-flight/{event.source_event_id}/{flight['id']}/0")
        if not isinstance(rows, list):
            return []
        return [(flight, row) for row in rows if isinstance(row, dict)]

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(fetch, flight) for flight in flights]
        for future in as_completed(futures):
            try:
                collected.extend(future.result())
            except Exception as exc:
                complete = False
                print(f"National flight skipped event={event.source_event_id} error={exc}", flush=True)

    fallback_tier = ORG_TIER.get(int(event.org_id), "ECNL")
    zip_lookup = ZipLookup()
    games: list[dict] = []
    seen: set[int] = set()
    for flight, match in collected:
        match_id = match.get("matchID")
        if match_id is None or match.get("isactive") == 0:
            continue
        if not match.get("hometeamID") or not match.get("awayteamID"):
            continue
        if int(match_id) in seen:
            continue
        seen.add(int(match_id))
        zip_code = "".join(ch for ch in str(match.get("zip") or "") if ch.isdigit())[:5]
        place = zip_lookup.lookup(zip_code) if zip_code else None
        if place:
            city, state = place
        else:
            city = event.city or "Unknown"
            state = event.state or "NA"
        row = game_row_from_match(
            match,
            catalog_name=event.name,
            flight_name=flight["name"],
            age=flight["age_group"],
            gender=flight["gender"],
            fallback_tier=fallback_tier,
            city=city,
            state=state,
            zip_code=zip_code,
        )
        if row is not None:
            games.append(row)
    return games, complete


def _upsert_catalog(
    session: Session,
    *,
    org_id: int,
    gender: str,
    parsed: dict,
    source_event_id: int | None,
) -> object:
    from app.models import LeagueEvent

    # SessionLocal leaves autoflush off, so a SELECT cannot see a LeagueEvent
    # added earlier in this transaction. Shared events such as 4414 are listed
    # on more than one schedule page; flush before the lookup so the second
    # listing updates that row instead of inserting a duplicate source_event_id.
    session.flush()
    name = " ".join(str(parsed["name"]).split())[:200]
    existing = None
    if source_event_id is not None:
        existing = session.scalar(select(LeagueEvent).where(LeagueEvent.source_event_id == source_event_id))
    if existing is None:
        existing = session.scalar(
            select(LeagueEvent).where(
                LeagueEvent.season == SEASON,
                LeagueEvent.org_id == org_id,
                LeagueEvent.name == name,
            )
        )
    kind = competition_kind(name)
    if existing is None:
        existing = LeagueEvent(
            source_event_id=source_event_id,
            name=name,
            season=SEASON,
            org_id=org_id,
            gender=gender if gender in {"boys", "girls"} else "boys",
            kind=kind,
            start_date=parsed.get("start_date"),
            end_date=parsed.get("end_date"),
            feature_url=parsed.get("feature_url"),
            city=_short(parsed.get("city"), 80),
            state=_state(parsed.get("state")),
            venue_name=_short(parsed.get("venue_name"), 160),
        )
        session.add(existing)
        return existing
    if existing.org_id == org_id:
        existing.gender = gender if gender in {"boys", "girls"} else existing.gender
    existing.kind = kind
    if source_event_id is not None and existing.source_event_id is None:
        existing.source_event_id = source_event_id
    if parsed.get("start_date") is not None:
        existing.start_date = parsed["start_date"]
    if parsed.get("end_date") is not None:
        existing.end_date = parsed["end_date"]
    if parsed.get("feature_url"):
        existing.feature_url = parsed["feature_url"]
    if parsed.get("city"):
        existing.city = _short(parsed["city"], 80)
    if _state(parsed.get("state")):
        existing.state = _state(parsed.get("state"))
    if parsed.get("venue_name"):
        existing.venue_name = _short(parsed["venue_name"], 160)
    return existing


def _fetch_text(url: str) -> str:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "ecnl-schedule-pilot", "Accept": "text/html"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def _pause() -> None:
    time.sleep(_HTML_PAUSE_SECONDS)


def _club_id(value: object) -> int | None:
    if value in (None, ""):
        return None
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number or None


def _split_place(text: str) -> tuple[str | None, str | None]:
    if "," not in text:
        return None, None
    city, _, state = text.rpartition(",")
    city_name = " ".join(city.split())
    state_code = " ".join(state.split()).upper()
    if len(state_code) != 2 or not city_name:
        return None, None
    return city_name[:80], state_code


def _short(value: object, limit: int) -> str | None:
    text = " ".join(str(value or "").split())
    if not text:
        return None
    return text[:limit]


def _state(value: object) -> str | None:
    text = " ".join(str(value or "").split()).upper()
    if len(text) != 2:
        return None
    return text
