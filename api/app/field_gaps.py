"""MLS city gaps, unpinned complexes, and TBD games.

Each call reads `game` and `venue_field_point` and returns one page of each
list plus the full count. The first list is one row per complex, not one row
per game. Saving a city and state writes only those columns, and only on the
MLS games in that blank-city group.

Nothing here inserts pins, changes venue names, field names, or scores, or
calls Geoapify, Maps, or a schedule refresh.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ingestion.normalizer import split_venue
from app.locations import _display_city, _display_name, _display_state, _is_tbd, make_venue_key
from app.models import ScheduleGame, VenueFieldPoint

MLS_SOURCE = "mls-assist"
PAGE_SIZE = 50
MAX_PAGE = 100_000
CITY_LIMIT = 80


class CityInputError(ValueError):
    """City or state cannot be stored as submitted."""


class GapGame(BaseModel):
    id: int
    name: str
    city: str
    state: str
    kickoff: datetime


class GapComplex(BaseModel):
    venue_key: str
    name: str
    city: str
    state: str
    game_count: int


class BlankCityLocation(BaseModel):
    name: str
    game_count: int
    state: str


@dataclass(frozen=True)
class BlankCityGroup:
    """One blank-city MLS complex. `game_ids` are the MLS rows still in the group."""

    name: str
    game_count: int
    state: str
    game_ids: tuple[int, ...]


class GamePage(BaseModel):
    total: int
    page: int
    rows: list[GapGame]


class ComplexPage(BaseModel):
    total: int
    page: int
    rows: list[GapComplex]


class LocationPage(BaseModel):
    total: int
    page: int
    rows: list[BlankCityLocation]


class FieldGaps(BaseModel):
    page_size: int
    blank_city_locations: LocationPage
    unpinned_complexes: ComplexPage
    tbd_games: GamePage


class BlankCitySave(BaseModel):
    location: str = ""
    city: str = ""
    state: str = ""


class BlankCitySaveResult(BaseModel):
    updated: int


@dataclass
class _Bucket:
    key: str
    names: Counter[str] = field(default_factory=Counter)
    cities: Counter[str] = field(default_factory=Counter)
    states: Counter[str] = field(default_factory=Counter)
    game_count: int = 0

    @property
    def name(self) -> str:
        return self.names.most_common(1)[0][0] if self.names else "TBD"

    @property
    def city(self) -> str:
        return self.cities.most_common(1)[0][0] if self.cities else ""

    @property
    def state(self) -> str:
        return self.states.most_common(1)[0][0] if self.states else ""


@dataclass
class _Location:
    names: Counter[str] = field(default_factory=Counter)
    states: Counter[str] = field(default_factory=Counter)
    game_ids: list[int] = field(default_factory=list)

    @property
    def name(self) -> str:
        if not self.names:
            return ""
        return sorted(self.names.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[0][0]

    @property
    def game_count(self) -> int:
        return sum(self.names.values())

    @property
    def state(self) -> str:
        """The state shared by every game in the group, or blank when they differ."""

        if len(self.states) != 1:
            return ""
        state = next(iter(self.states))
        return state


def _stored_name(value: str | None) -> str:
    return " ".join((value or "").replace("\xa0", " ").split())


def location_name(venue_name: str | None, field_name: str | None) -> str:
    """Complex used to group blank-city MLS games.

    A stored field name means the pitch already sits on its own column, so
    the location is venue_name. When the number is still inside venue_name,
    `split_venue` peels it. Field 2 and the bare complex are one location.
    """

    venue = _stored_name(venue_name)
    stored_pitch = _stored_name(field_name)
    peeled, number = split_venue(venue)
    if stored_pitch and not number:
        return venue
    return peeled or venue


def _moment(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _page_index(page: int) -> int:
    if page < 1:
        return 1
    if page > MAX_PAGE:
        return MAX_PAGE
    return page


def collect_page(rows: Iterable, page: int, page_size: int = PAGE_SIZE) -> tuple[list, int]:
    """Keep one page and the total. Later rows are counted and dropped."""

    page = _page_index(page)
    size = page_size if page_size > 0 else PAGE_SIZE
    start = (page - 1) * size
    end = start + size
    kept: list = []
    total = 0
    for row in rows:
        if start <= total < end:
            kept.append(row)
        total += 1
    return kept, total


def _game(row) -> GapGame:
    return GapGame(
        id=int(row.id),
        name=_stored_name(row.venue_name),
        city=_display_city(row.city or ""),
        state=_display_state(row.state or ""),
        kickoff=row.starts_at,
    )


def _game_columns():
    return (
        ScheduleGame.id,
        ScheduleGame.venue_name,
        ScheduleGame.field_name,
        ScheduleGame.city,
        ScheduleGame.state,
        ScheduleGame.starts_at,
    )


def _mls_rows(session: Session):
    return session.execute(select(*_game_columns()).where(ScheduleGame.source == MLS_SOURCE)).all()


def _index_blank(rows) -> dict[str, _Location]:
    groups: dict[str, _Location] = {}
    for row in rows:
        raw = row.venue_name or ""
        if _display_city(row.city or "") != "" or _is_tbd(raw):
            continue
        label = location_name(raw, row.field_name)
        group = groups.get(label.casefold())
        if group is None:
            group = _Location()
            groups[label.casefold()] = group
        group.names[label] += 1
        group.states[_display_state(row.state or "")] += 1
        group.game_ids.append(int(row.id))
    return groups


def _location_rows(groups: dict[str, _Location]) -> list[BlankCityLocation]:
    rows = [
        BlankCityLocation(name=group.name, game_count=group.game_count, state=group.state)
        for group in groups.values()
    ]
    rows.sort(key=lambda row: (row.name.casefold(), row.name))
    return rows


def blank_city_groups(session: Session) -> list[BlankCityGroup]:
    """Every blank-city MLS complex, in the same order as the admin list.

    Field numbers fold through `location_name`. TBD is left out. A shared
    state is kept. Mixed states come back blank. Nothing is written.
    """

    groups = _index_blank(_mls_rows(session))
    rows = [
        BlankCityGroup(
            name=group.name,
            game_count=group.game_count,
            state=group.state,
            game_ids=tuple(group.game_ids),
        )
        for group in groups.values()
    ]
    rows.sort(key=lambda row: (row.name.casefold(), row.name))
    return rows


def unpinned_mls_complexes(session: Session) -> list[GapComplex]:
    """MLS complexes with a city and no venue_field_point row.

    A miss row is a pin row. A manual pin is a pin row. TBD is skipped.
    ECNL games are not read. Nothing is written.
    """

    pin_keys = set(session.scalars(select(VenueFieldPoint.venue_key)).all())
    return _unpinned_from_rows(_mls_rows(session), pin_keys)


def mls_city_complexes(session: Session) -> list[GapComplex]:
    """MLS complexes that have a city, including ones that already have a pin.

    TBD is skipped. A blank city is skipped. ECNL games are not read.
    Nothing is written.
    """

    return _unpinned_from_rows(_mls_rows(session), set())


def _unpinned_from_rows(rows, pin_keys: set[str]) -> list[GapComplex]:
    buckets: dict[str, _Bucket] = {}
    for row in rows:
        raw = row.venue_name or ""
        city = _display_city(row.city or "")
        display = _display_name(raw)
        if _is_tbd(raw) or display == "TBD" or city == "":
            continue
        state = _display_state(row.state or "")
        key = make_venue_key(display, city, state)
        bucket = buckets.get(key)
        if bucket is None:
            bucket = _Bucket(key)
            buckets[key] = bucket
        bucket.names[display] += 1
        bucket.cities[city] += 1
        if state:
            bucket.states[state] += 1
        bucket.game_count += 1
    complexes = [
        GapComplex(
            venue_key=bucket.key,
            name=bucket.name,
            city=bucket.city,
            state=bucket.state,
            game_count=bucket.game_count,
        )
        for bucket in buckets.values()
        if bucket.city and bucket.key not in pin_keys
    ]
    complexes.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold()))
    return complexes


def read_field_gaps(
    session: Session,
    *,
    blank_page: int = 1,
    complex_page: int = 1,
    tbd_page: int = 1,
) -> FieldGaps:
    """Load one page of each list from the database. Nothing is written.

    The blank-city page holds at most `PAGE_SIZE` locations. Its total is the
    number of locations, not the number of games. The other two lists are
    unchanged: one page of complexes, one page of TBD games.
    """

    blank_page = _page_index(blank_page)
    complex_page = _page_index(complex_page)
    tbd_page = _page_index(tbd_page)

    pin_keys = set(session.scalars(select(VenueFieldPoint.venue_key)).all())
    mls_rows = _mls_rows(session)
    locations = _location_rows(_index_blank(mls_rows))
    complexes = _unpinned_from_rows(mls_rows, pin_keys)
    tbd_candidates = session.execute(select(*_game_columns()).where(ScheduleGame.venue_name.ilike("%tbd%"))).all()
    tbd = [row for row in tbd_candidates if _is_tbd(row.venue_name or "")]

    complexes.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold()))
    tbd.sort(key=lambda row: (_moment(row.starts_at), int(row.id)))

    blank_page_rows, blank_total = collect_page(locations, blank_page)
    complex_page_rows, complex_total = collect_page(complexes, complex_page)
    tbd_page_rows, tbd_total = collect_page(tbd, tbd_page)
    return FieldGaps(
        page_size=PAGE_SIZE,
        blank_city_locations=LocationPage(total=blank_total, page=blank_page, rows=blank_page_rows),
        unpinned_complexes=ComplexPage(total=complex_total, page=complex_page, rows=complex_page_rows),
        tbd_games=GamePage(total=tbd_total, page=tbd_page, rows=[_game(row) for row in tbd_page_rows]),
    )


def _clean_place(city: str, state: str) -> tuple[str, str]:
    cleaned_city = _display_city(city)
    cleaned_state = _display_state(state)
    if not cleaned_city and not cleaned_state:
        return "", ""
    if len(cleaned_city) > CITY_LIMIT:
        raise CityInputError("City is too long.")
    if cleaned_state and (len(cleaned_state) != 2 or not cleaned_state.isalpha()):
        raise CityInputError("State must be a two-letter code.")
    return cleaned_city, cleaned_state


def save_blank_city(session: Session, location: str, city: str, state: str) -> int:
    """Write the submitted city and state onto each MLS game in the group.

    Both boxes blank does nothing. A city is stored only when one was
    submitted. Venue name, field name, scores, pins, and ECNL rows stay as
    they are. Returns the number of MLS games updated.
    """

    cleaned_city, cleaned_state = _clean_place(city, state)
    if not cleaned_city and not cleaned_state:
        return 0
    label = location_name(location, None)
    group = _index_blank(_mls_rows(session)).get(label.casefold())
    if group is None or not group.game_ids:
        return 0
    result = session.execute(
        update(ScheduleGame)
        .where(ScheduleGame.id.in_(group.game_ids), ScheduleGame.source == MLS_SOURCE)
        .values(city=cleaned_city, state=cleaned_state)
    )
    updated = int(result.rowcount or 0)
    if updated:
        session.commit()
    else:
        session.rollback()
    return updated
