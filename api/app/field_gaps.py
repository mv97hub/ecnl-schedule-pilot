"""Read-only MLS city gaps, unpinned complexes, and TBD games.

Each call reads `game` and `venue_field_point`. It returns one page of each
list plus the full count. It does not insert or update pins, cities, venue
names, or field names, and it does not call Geoapify, Maps, or a schedule
refresh.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.locations import _display_city, _display_name, _display_state, _is_tbd, make_venue_key
from app.models import ScheduleGame, VenueFieldPoint

MLS_SOURCE = "mls-assist"
PAGE_SIZE = 50
MAX_PAGE = 100_000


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


class GamePage(BaseModel):
    total: int
    page: int
    rows: list[GapGame]


class ComplexPage(BaseModel):
    total: int
    page: int
    rows: list[GapComplex]


class FieldGaps(BaseModel):
    page_size: int
    blank_city_games: GamePage
    unpinned_complexes: ComplexPage
    tbd_games: GamePage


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


def _stored_name(value: str | None) -> str:
    return " ".join((value or "").replace("\xa0", " ").split())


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
        ScheduleGame.city,
        ScheduleGame.state,
        ScheduleGame.starts_at,
    )


def unpinned_mls_complexes(session: Session) -> list[GapComplex]:
    """MLS complexes with a city and no venue_field_point row.

    A miss row is a pin row. A manual pin is a pin row. TBD is skipped.
    ECNL games are not read. Nothing is written.
    """

    pin_keys = set(session.scalars(select(VenueFieldPoint.venue_key)).all())
    rows = session.execute(select(*_game_columns()).where(ScheduleGame.source == MLS_SOURCE)).all()
    return _unpinned_from_rows(rows, pin_keys)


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

    The response holds at most `PAGE_SIZE` blank-city games, unpinned complexes,
    and TBD games. Totals still count the whole list.
    """

    blank_page = _page_index(blank_page)
    complex_page = _page_index(complex_page)
    tbd_page = _page_index(tbd_page)

    pin_keys = set(session.scalars(select(VenueFieldPoint.venue_key)).all())
    mls_rows = session.execute(select(*_game_columns()).where(ScheduleGame.source == MLS_SOURCE)).all()

    blank = []
    for row in mls_rows:
        raw = row.venue_name or ""
        city = _display_city(row.city or "")
        if city == "" and not _is_tbd(raw):
            blank.append(row)

    complexes = _unpinned_from_rows(mls_rows, pin_keys)
    tbd_candidates = session.execute(select(*_game_columns()).where(ScheduleGame.venue_name.ilike("%tbd%"))).all()
    tbd = [row for row in tbd_candidates if _is_tbd(row.venue_name or "")]

    blank.sort(key=lambda row: (_stored_name(row.venue_name).casefold(), _moment(row.starts_at), int(row.id)))
    complexes.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold()))
    tbd.sort(key=lambda row: (_moment(row.starts_at), int(row.id)))

    blank_page_rows, blank_total = collect_page(blank, blank_page)
    complex_page_rows, complex_total = collect_page(complexes, complex_page)
    tbd_page_rows, tbd_total = collect_page(tbd, tbd_page)
    return FieldGaps(
        page_size=PAGE_SIZE,
        blank_city_games=GamePage(total=blank_total, page=blank_page, rows=[_game(row) for row in blank_page_rows]),
        unpinned_complexes=ComplexPage(total=complex_total, page=complex_page, rows=complex_page_rows),
        tbd_games=GamePage(total=tbd_total, page=tbd_page, rows=[_game(row) for row in tbd_page_rows]),
    )
