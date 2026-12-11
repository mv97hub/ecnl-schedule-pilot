"""Read-only MLS city gaps, unpinned complexes, and TBD games.

Each call reads `game` and `venue_field_point`. It does not insert or update
pins, cities, venue names, or field names, and it does not call Geoapify,
Maps, or a schedule refresh.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.locations import _display_city, _display_name, _display_state, _is_tbd, make_venue_key
from app.models import ScheduleGame, VenueFieldPoint

MLS_SOURCE = "mls-assist"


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


class FieldGaps(BaseModel):
    blank_city_games: list[GapGame]
    unpinned_complexes: list[GapComplex]
    tbd_games: list[GapGame]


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


def _game(row) -> GapGame:
    return GapGame(
        id=int(row.id),
        name=_stored_name(row.venue_name),
        city=_display_city(row.city or ""),
        state=_display_state(row.state or ""),
        kickoff=row.starts_at,
    )


def read_field_gaps(session: Session) -> FieldGaps:
    """Load the three lists from the database. Nothing is written."""

    pin_keys = set(session.scalars(select(VenueFieldPoint.venue_key)).all())
    mls_rows = session.execute(
        select(
            ScheduleGame.id,
            ScheduleGame.venue_name,
            ScheduleGame.city,
            ScheduleGame.state,
            ScheduleGame.starts_at,
        ).where(ScheduleGame.source == MLS_SOURCE)
    ).all()

    blank: list[GapGame] = []
    buckets: dict[str, _Bucket] = {}
    for row in mls_rows:
        raw = row.venue_name or ""
        city = _display_city(row.city or "")
        if city == "" and not _is_tbd(raw):
            blank.append(_game(row))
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
    tbd_rows = session.execute(
        select(
            ScheduleGame.id,
            ScheduleGame.venue_name,
            ScheduleGame.city,
            ScheduleGame.state,
            ScheduleGame.starts_at,
        ).where(ScheduleGame.venue_name.ilike("%tbd%"))
    ).all()
    tbd = [_game(row) for row in tbd_rows if _is_tbd(row.venue_name or "")]

    blank.sort(key=lambda game: (game.name.casefold(), _moment(game.kickoff), game.id))
    complexes.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold()))
    tbd.sort(key=lambda game: (_moment(game.kickoff), game.id))
    return FieldGaps(blank_city_games=blank, unpinned_complexes=complexes, tbd_games=tbd)
