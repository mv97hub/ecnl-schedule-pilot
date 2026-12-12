"""One built GET /teams catalog per filter set, in this API process.

Gender, league, and age group each get their own catalog. Search text and
id lookups stay uncached: those keys change per page. The stored value is
the JSON bytes of the built list, so a later request does not query
Postgres or build the list again, and a caller cannot mutate the cached
rows.

A successful schedule refresh drops every entry. The cron runs in another
process, so this process also checks the latest successful schedule finish
while a catalog is cached. A short TTL covers a missed check.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock
from time import monotonic

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import engine
from app.models import DataRefresh
from app.schemas import TeamOut

CATALOG_TTL_SECONDS = 60
REFRESH_CHECK_SECONDS = 5
_MAX_ENTRIES = 64


@dataclass(frozen=True)
class CatalogKey:
    """Filters that change the picker catalog. Blank age group means every age."""

    gender: str
    league: str
    age_group: str


_lock = Lock()
_entries: dict[CatalogKey, tuple[float, bytes]] = {}
_seen_finish: tuple[datetime, int] | None = None
_seen_ready = False
_last_check = 0.0


def encode_team_catalog(teams: list[TeamOut]) -> bytes:
    """JSON bytes FastAPI would send for this list. One encoding, then reused."""

    return JSONResponse(content=jsonable_encoder(teams)).body


def get_catalog(key: CatalogKey) -> bytes | None:
    """The cached JSON, or None when this process should build the list."""

    if _refresh_landed():
        clear_team_catalog()
    now = monotonic()
    with _lock:
        found = _entries.get(key)
        if found is None:
            return None
        stored_at, body = found
        if now - stored_at >= CATALOG_TTL_SECONDS:
            _entries.pop(key, None)
            return None
        return body


def store_catalog(key: CatalogKey, body: bytes) -> None:
    if not isinstance(body, bytes):
        raise TypeError("catalog body must be bytes")
    now = monotonic()
    with _lock:
        _entries.pop(key, None)
        _entries[key] = (now, body)
        expired = [item for item, (stored_at, _) in _entries.items() if now - stored_at >= CATALOG_TTL_SECONDS]
        for item in expired:
            _entries.pop(item, None)
        while len(_entries) > _MAX_ENTRIES:
            _entries.pop(next(iter(_entries)))


def note_schedule_finish(finish: tuple[datetime, int] | None) -> None:
    """Remember the schedule success this catalog was built from."""

    global _seen_finish, _seen_ready, _last_check
    with _lock:
        _seen_finish = finish
        _seen_ready = True
        _last_check = monotonic()


def clear_team_catalog() -> None:
    """Drop every cached catalog. The schedule refresh calls this after it commits."""

    with _lock:
        _entries.clear()


def reset_team_catalog() -> None:
    """Drop catalogs and the refresh clock. Tests use this so cases do not leak."""

    global _seen_finish, _seen_ready, _last_check
    with _lock:
        _entries.clear()
        _seen_finish = None
        _seen_ready = False
        _last_check = 0.0


def latest_schedule_success(session: Session) -> tuple[datetime, int] | None:
    """Newest successful schedule finish, or None when this database has not had one."""

    row = session.execute(
        select(DataRefresh.finished_at, DataRefresh.id)
        .where(
            DataRefresh.status == "success",
            DataRefresh.job == "schedule",
            DataRefresh.finished_at.is_not(None),
        )
        .order_by(DataRefresh.finished_at.desc(), DataRefresh.id.desc())
        .limit(1)
    ).first()
    if row is None:
        return None
    finished_at, refresh_id = row
    if finished_at is None:
        return None
    return (_instant(finished_at), int(refresh_id))


def _instant(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _refresh_landed() -> bool:
    """True when a schedule success newer than the cached catalogs has committed.

    The check is skipped unless a catalog is already stored and the last look
    is older than REFRESH_CHECK_SECONDS. A hit inside that window does not
    open Postgres.
    """

    global _seen_finish, _seen_ready, _last_check
    with _lock:
        if not _entries:
            return False
        if _seen_ready and monotonic() - _last_check < REFRESH_CHECK_SECONDS:
            return False
        _last_check = monotonic()
    try:
        with Session(engine) as session:
            finish = latest_schedule_success(session)
    except Exception:
        return False
    with _lock:
        if not _seen_ready:
            _seen_finish = finish
            _seen_ready = True
            return False
        if finish == _seen_finish:
            return False
        _seen_finish = finish
        return True
