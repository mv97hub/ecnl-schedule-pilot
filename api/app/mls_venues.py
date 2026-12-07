"""City and field pin for an MLS game that arrived with only a venue name.

A cleaned name that already belongs to one city is given that city and state.
The same park check used for ECNL then runs. A saved pin that is not the
named park, stadium, or school is replaced. A city, county, or state center
is not stored. A name that matches several cities stays blank. A name that
matches nothing is looked up on its own, and an ambiguous result stays blank.

The schedule refresh copies a known city and does not call Geoapify. The
park check runs from ``scripts/backfill_mls_field_points.py``. That script
can also try named clubs only: the club plus its conference, then the field
with that city and state, and only on games where that club is home.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.locations import clean_venue_for_geocoding, make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import (
    PIN_RULE_ADMIN,
    PIN_RULE_MANUAL,
    PIN_RULE_MATCH,
    PIN_RULE_MISS,
    PROVIDER,
    FieldLookup,
    NamedFieldLookup,
    PlacesUnavailable,
    geocode_city_point,
    lookup_club_city,
    lookup_field_pin,
    lookup_named_field,
    miles_between,
)

MLS_SOURCE = "mls-assist"
SAME_FIELD_MILES = 0.5
CITY_CENTER_MILES = 1.0
_HAND_SET = frozenset({PIN_RULE_ADMIN, PIN_RULE_MANUAL})
_DECIDED = frozenset(
    {
        PIN_RULE_MATCH,
        PIN_RULE_MISS,
        PIN_RULE_ADMIN,
        PIN_RULE_MANUAL,
        "maps-mismatch",
        "maps-failed",
        "maps-result",
    }
)


@dataclass(frozen=True)
class KnownPlace:
    name: str
    city: str
    state: str


@dataclass
class FieldPass:
    copied: int = 0
    replaced: int = 0
    kept: int = 0
    dropped_centroid: int = 0
    named_accepted: int = 0
    named_rejected: int = 0
    ambiguous: int = 0
    unavailable: int = 0
    lines: list[str] = field(default_factory=list)


def _label(venue_name: str) -> str:
    return clean_venue_for_geocoding(venue_name or "").strip()


def _blank(city: str | None, state: str | None) -> bool:
    return not " ".join((city or "").replace("\xa0", " ").split()) or not " ".join((state or "").replace("\xa0", " ").split())


def _place_spellings(session: Session) -> tuple[dict[str, KnownPlace], set[str]]:
    """One city for a cleaned name, or the name when several cities already use it."""

    displays: dict[str, dict[tuple[str, str], Counter[tuple[str, str]]]] = {}
    labels: dict[str, Counter[str]] = {}
    rows = session.execute(
        select(ScheduleGame.venue_name, ScheduleGame.city, ScheduleGame.state).where(
            func.length(func.trim(ScheduleGame.city)) > 0,
            func.length(func.trim(ScheduleGame.state)) > 0,
        )
    ).all()
    for venue_name, city, state in rows:
        label = _label(venue_name)
        if not label or label.casefold() == "tbd":
            continue
        city_text = " ".join((city or "").replace("\xa0", " ").split())
        state_text = " ".join((state or "").replace("\xa0", " ").split()).upper()
        if not city_text or not state_text:
            continue
        key = label.casefold()
        folded = (city_text.casefold(), state_text)
        displays.setdefault(key, {}).setdefault(folded, Counter())[(city_text, state_text)] += 1
        labels.setdefault(key, Counter())[label] += 1
    unique: dict[str, KnownPlace] = {}
    ambiguous: set[str] = set()
    for key, folded in displays.items():
        if len(folded) != 1:
            ambiguous.add(key)
            continue
        spelling = next(iter(folded.values()))
        city_text, state_text = spelling.most_common(1)[0][0]
        unique[key] = KnownPlace(labels[key].most_common(1)[0][0], city_text, state_text)
    return unique, ambiguous


def inherit_known_cities(session: Session) -> int:
    """Copy one saved city onto blank MLS games. Does not geocode and does not clear a city."""

    unique, _ambiguous = _place_spellings(session)
    if not unique:
        return 0
    blank = session.scalars(
        select(ScheduleGame).where(
            ScheduleGame.source == MLS_SOURCE,
            or_(
                func.length(func.trim(ScheduleGame.city)) == 0,
                func.length(func.trim(ScheduleGame.state)) == 0,
            ),
        )
    ).all()
    copied = 0
    for game in blank:
        if not _blank(game.city, game.state):
            continue
        label = _label(game.venue_name)
        place = unique.get(label.casefold())
        if place is None:
            continue
        game.city = place.city
        game.state = place.state
        copied += 1
    return copied


def _hand_set(row: VenueFieldPoint | None) -> bool:
    return row is not None and (row.pin_rule or "") in _HAND_SET


def _near(latitude: float | None, longitude: float | None, other_lat: float, other_lng: float, limit: float) -> bool:
    if latitude is None or longitude is None:
        return False
    return miles_between(latitude, longitude, other_lat, other_lng) <= limit


def _city_center(latitude: float | None, longitude: float | None, city: str, state: str) -> bool:
    if latitude is None or longitude is None:
        return False
    try:
        point = geocode_city_point(city, state)
    except PlacesUnavailable:
        return False
    if point is None:
        return False
    return miles_between(latitude, longitude, point[0], point[1]) <= CITY_CENTER_MILES


def _write_park(row: VenueFieldPoint, hit, now: datetime) -> None:
    row.status = "found"
    row.provider = PROVIDER
    row.place_id = hit.place_id
    row.formatted_address = hit.formatted_address
    row.latitude = hit.latitude
    row.longitude = hit.longitude
    row.geocode_kind = "venue"
    row.pin_rule = PIN_RULE_MATCH
    row.fetched_at = now


def _drop_point(row: VenueFieldPoint, now: datetime) -> None:
    row.status = "miss"
    row.provider = None
    row.place_id = None
    row.formatted_address = None
    row.latitude = None
    row.longitude = None
    row.geocode_kind = "rejected"
    row.pin_rule = PIN_RULE_MISS
    row.fetched_at = now


def _ensure_point(session: Session, key: str, name: str, city: str, state: str) -> VenueFieldPoint:
    row = session.get(VenueFieldPoint, key)
    if row is not None:
        return row
    row = VenueFieldPoint(
        venue_key=key,
        venue_name=name[:160],
        city=city[:80],
        state=(state or "")[:2],
        status="miss",
        fetched_at=datetime.now(UTC),
    )
    session.add(row)
    return row


def apply_known_park(session: Session, place: KnownPlace, lookup: FieldLookup) -> str:
    """Store the park check for one city. A centroid is not written over the field."""

    key = make_venue_key(place.name, place.city, place.state)
    row = session.get(VenueFieldPoint, key)
    if _hand_set(row):
        return "manual"
    hit = lookup.hit
    now = datetime.now(UTC)
    if lookup.outcome == "accepted" and hit is not None and hit.kind != "city":
        if row is not None and _near(row.latitude, row.longitude, hit.latitude, hit.longitude, SAME_FIELD_MILES):
            return "kept"
        target = row or _ensure_point(session, key, place.name, place.city, place.state)
        _write_park(target, hit, now)
        target.city = place.city[:80]
        target.state = place.state[:2]
        return "replaced"
    if row is not None and _city_center(row.latitude, row.longitude, place.city, place.state):
        _drop_point(row, now)
        return "dropped-centroid"
    return "unchanged"


def apply_named_park(session: Session, name: str, games: list[ScheduleGame], lookup: NamedFieldLookup) -> str:
    """Store one unambiguous field. Several places, or a city center, leave the games blank."""

    if lookup.outcome == "accepted" and lookup.hit is not None and lookup.city and lookup.state and lookup.hit.kind != "city":
        for game in games:
            if _blank(game.city, game.state):
                game.city = lookup.city[:80]
                game.state = lookup.state[:2]
        key = make_venue_key(name, lookup.city, lookup.state)
        row = session.get(VenueFieldPoint, key)
        if _hand_set(row):
            return "manual"
        hit = lookup.hit
        if row is not None and _near(row.latitude, row.longitude, hit.latitude, hit.longitude, SAME_FIELD_MILES):
            _forget_blank_miss(session, name, key)
            return "kept"
        target = row or _ensure_point(session, key, name, lookup.city, lookup.state)
        _write_park(target, hit, datetime.now(UTC))
        target.city = lookup.city[:80]
        target.state = lookup.state[:2]
        _forget_blank_miss(session, name, key)
        return "saved"
    kind = "ambiguous" if lookup.outcome == "ambiguous" else "rejected"
    row = _ensure_point(session, make_venue_key(name, "", ""), name, "", "")
    if not _hand_set(row):
        _drop_point(row, datetime.now(UTC))
        row.geocode_kind = kind
    return kind


def _forget_blank_miss(session: Session, name: str, kept_key: str) -> None:
    blank_key = make_venue_key(name, "", "")
    if blank_key == kept_key:
        return
    row = session.get(VenueFieldPoint, blank_key)
    if row is not None:
        session.delete(row)


def _mls_games(session: Session) -> list[ScheduleGame]:
    return list(session.scalars(select(ScheduleGame).where(ScheduleGame.source == MLS_SOURCE)).all())


def _grouped_mls(session: Session) -> dict[str, list[ScheduleGame]]:
    grouped: dict[str, list[ScheduleGame]] = {}
    for game in _mls_games(session):
        label = _label(game.venue_name)
        if not label:
            continue
        grouped.setdefault(label.casefold(), []).append(game)
    return grouped


def _decided_miss(session: Session, name: str) -> bool:
    row = session.get(VenueFieldPoint, make_venue_key(name, "", ""))
    return row is not None and (row.pin_rule or "") in _DECIDED


def pass_mls_fields(session: Session, *, retry_failed: bool = False, before_lookup=None, commit_each: bool = False) -> FieldPass:
    """Copy known cities, recheck those pins, then look up names that match nothing.

    ``before_lookup`` runs once before each Geoapify call. The schedule refresh
    does not call this. ``commit_each`` stores every lookup before the next one.
    """

    result = FieldPass(copied=inherit_known_cities(session))
    session.flush()
    if commit_each:
        session.commit()
    unique, ambiguous = _place_spellings(session)
    grouped = _grouped_mls(session)
    for key, games in sorted(grouped.items()):
        label = _label(games[0].venue_name) or key
        if key == "tbd" or key in ambiguous:
            result.ambiguous += 1
            result.lines.append(f"- {label} — several cities. Left blank.")
            continue
        place = unique.get(key)
        if place is not None:
            if before_lookup is not None:
                before_lookup()
            try:
                lookup = lookup_field_pin(place.name, place.city, place.state)
            except PlacesUnavailable:
                result.unavailable += 1
                result.lines.append(f"- {place.name}, {place.city}, {place.state} — lookup unavailable. Pin left as stored.")
                continue
            outcome = apply_known_park(session, place, lookup)
            if outcome == "replaced":
                result.replaced += 1
            elif outcome == "kept":
                result.kept += 1
            elif outcome == "dropped-centroid":
                result.dropped_centroid += 1
            result.lines.append(f"- {place.name}, {place.city}, {place.state} — {outcome}.")
            if commit_each:
                session.commit()
            continue
        if not retry_failed and _decided_miss(session, label):
            result.named_rejected += 1
            result.lines.append(f"- {label} — already decided. Left blank.")
            continue
        blanks = [game for game in games if _blank(game.city, game.state)]
        if not blanks:
            continue
        if before_lookup is not None:
            before_lookup()
        try:
            named = lookup_named_field(label)
        except PlacesUnavailable:
            result.unavailable += 1
            result.lines.append(f"- {label} — lookup unavailable. Left blank.")
            continue
        outcome = apply_named_park(session, label, blanks, named)
        if outcome == "saved":
            result.named_accepted += 1
            result.lines.append(f"- {label} — {named.city}, {named.state}. Park check passed.")
        elif outcome == "kept" or outcome == "manual":
            result.kept += 1
            result.lines.append(f"- {label} — {outcome}.")
        else:
            result.named_rejected += 1
            result.lines.append(f"- {label} — {outcome}. Left blank.")
        if commit_each:
            session.commit()
    return result


def _club_names(names: list[str]) -> list[str]:
    chosen: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = " ".join((raw or "").split())
        key = name.casefold()
        if not name or key in seen:
            continue
        seen.add(key)
        chosen.append(name)
    return chosen


def pass_home_club_fields(
    session: Session,
    club_names: list[str],
    *,
    before_lookup=None,
    commit_each: bool = False,
) -> FieldPass:
    """City from the club and its conference, then the park check, for those home games.

    Other clubs are not read. ``TBD`` is skipped. A game where this club is the
    away side is left as stored. The schedule refresh does not call this.
    """

    result = FieldPass()
    wanted = _club_names(club_names)
    if not wanted:
        return result
    teams = list(
        session.scalars(
            select(ScheduleTeam).where(
                ScheduleTeam.source == MLS_SOURCE,
                func.lower(ScheduleTeam.name).in_([name.casefold() for name in wanted]),
            )
        ).all()
    )
    by_name: dict[str, list[ScheduleTeam]] = {}
    for team in teams:
        by_name.setdefault(team.name.casefold(), []).append(team)
    for requested in wanted:
        group = by_name.get(requested.casefold(), [])
        if not group:
            result.lines.append(f"- {requested} — no MLS club with that name. Nothing written.")
            continue
        display = group[0].name
        conference_of = {team.id: team.conference for team in group}
        games = list(
            session.scalars(
                select(ScheduleGame).where(
                    ScheduleGame.source == MLS_SOURCE,
                    ScheduleGame.home_team_id.in_([team.id for team in group]),
                    ScheduleGame.is_conference_game.is_(True),
                )
            ).all()
        )
        skipped_tbd = False
        buckets: dict[tuple[str, str], list[ScheduleGame]] = {}
        for game in games:
            label = _label(game.venue_name)
            if not label or label.casefold() == "tbd":
                skipped_tbd = True
                continue
            if not _blank(game.city, game.state):
                continue
            conference = conference_of.get(game.home_team_id) or ""
            if not conference:
                continue
            buckets.setdefault((conference, label), []).append(game)
        if skipped_tbd:
            result.lines.append(f"- {display} — TBD skipped.")
        by_conference: dict[str, dict[str, list[ScheduleGame]]] = {}
        for (conference, label), rows in buckets.items():
            by_conference.setdefault(conference, {})[label] = rows
        for conference in sorted(by_conference):
            if before_lookup is not None:
                before_lookup()
            try:
                place = lookup_club_city(display, conference)
            except PlacesUnavailable:
                result.unavailable += 1
                result.lines.append(f"- {display}, {conference} — lookup unavailable. Left blank.")
                continue
            if place is None:
                result.named_rejected += 1
                result.lines.append(f"- {display}, {conference} — no city from the club search. Left blank.")
                continue
            city, state = place
            result.lines.append(f"- {display}, {conference} — {city}, {state}.")
            for label in sorted(by_conference[conference]):
                rows = by_conference[conference][label]
                for game in rows:
                    if _blank(game.city, game.state):
                        game.city = city[:80]
                        game.state = state[:2]
                        result.copied += 1
                if before_lookup is not None:
                    before_lookup()
                try:
                    lookup = lookup_field_pin(label, city, state)
                except PlacesUnavailable:
                    result.unavailable += 1
                    result.lines.append(f"- {label}, {city}, {state} — lookup unavailable. City kept. Pin left as stored.")
                    if commit_each:
                        session.commit()
                    continue
                outcome = apply_known_park(session, KnownPlace(label, city, state), lookup)
                if outcome == "replaced":
                    result.replaced += 1
                elif outcome == "kept":
                    result.kept += 1
                elif outcome == "dropped-centroid":
                    result.dropped_centroid += 1
                elif outcome == "unchanged":
                    result.named_rejected += 1
                result.lines.append(f"- {label}, {city}, {state} — {outcome}. Home games: {len(rows)}.")
                if commit_each:
                    session.commit()
    return result
