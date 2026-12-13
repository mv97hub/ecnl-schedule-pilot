"""Shared read-only helpers for the MLS Places follow-up dry runs.

Snapshot writing, resume, and the Places key check live here so both scripts
keep the same guards. Nothing in this module writes a pin or a game.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.google_places import PlacesUnavailable, maps_api_key

_LOOKUP_BACKOFF_SECONDS = (1.0, 2.0, 4.0)
_SECRET_MARKERS = (
    "apikey",
    "api_key",
    "authorization",
    "password",
    "google_maps_api_key",
    "geoapify_api_key",
    "database_url",
    "bearer",
    "next_public",
    "expo_public",
)


@dataclass(frozen=True)
class ComplexTarget:
    venue_key: str
    name: str
    city: str
    state: str
    game_count: int


def read_only(session) -> None:
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.connection().exec_driver_sql("SET TRANSACTION READ ONLY")


def blank(value: str) -> str:
    return " ".join((value or "").replace("\t", " ").replace("\n", " ").split())


def emit(line: str) -> None:
    """Print one dry-run line. A line that contains the Places key is refused."""

    secret = maps_api_key()
    if secret and secret in line:
        raise SystemExit("Refusing to print a line that contains the Places key.")
    print(line, flush=True)


def counts(rows: list[dict]) -> dict[str, int]:
    hits = sum(1 for row in rows if row.get("latitude") is not None and row.get("longitude") is not None and not row.get("skipped"))
    skipped = sum(1 for row in rows if row.get("skipped"))
    return {"candidates": len(rows), "hits": hits, "skipped": skipped, "misses": len(rows) - hits - skipped}


def status_label(row: dict) -> str:
    if row.get("latitude") is not None and row.get("longitude") is not None and not row.get("skipped"):
        return "hit"
    if row.get("skipped"):
        return "skipped"
    return "miss"


def coordinate_text(value: object) -> str:
    if value is None:
        return ""
    return f"{float(value):.6f}"


def _reject_secrets(payload: dict, text: str) -> None:
    secret = maps_api_key()
    if secret and secret in text:
        raise SystemExit("Snapshot would contain the Places key. Nothing was written.")

    def walk(value: object) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                folded = str(key).casefold().replace("-", "_")
                if any(marker in folded for marker in _SECRET_MARKERS):
                    raise SystemExit("Snapshot would contain a secret field. Nothing was written.")
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(payload)


def write_snapshot(path: Path, rows: list[dict], *, complete: bool, note: str) -> None:
    payload = {
        "captured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "complete": complete,
        "dry_run": True,
        "writes_pins": False,
        "provider": "google-places",
        "note": note,
        "counts": counts(rows),
        "complexes": rows,
    }
    text = json.dumps(payload, indent=2) + "\n"
    _reject_secrets(payload, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def load_partial(path: Path) -> list[dict] | None:
    """Rows already finished in an incomplete snapshot.

    None means start over: there is no snapshot, it is finished, or it is
    not a partial complex list. A finished snapshot is replaced by a fresh run.
    """

    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or payload.get("complete") is True:
        return None
    complexes = payload.get("complexes")
    if not isinstance(complexes, list):
        return None
    return [row for row in complexes if isinstance(row, dict)]


def _sort_key(name: str, state: str, city: str) -> tuple[str, str, str]:
    return (name.casefold(), state, city.casefold())


def _done_sort_key(item: dict) -> tuple[str, str, str]:
    state = str(item.get("state") or item.get("stored_state") or "")
    city = str(item.get("city") or item.get("stored_city") or "")
    return _sort_key(str(item.get("name") or ""), state, city)


def _pending_after(targets: list[ComplexTarget], done: list[dict]) -> list[ComplexTarget] | None:
    last = done[-1]
    last_key = str(last.get("venue_key") or "")
    if last_key:
        for index, row in enumerate(targets):
            if row.venue_key == last_key:
                return list(targets[index + 1 :])
    name = str(last.get("name") or "")
    if not name and not last_key:
        return None
    last_sort = _done_sort_key(last)
    return [row for row in targets if _sort_key(row.name, row.state, row.city) > last_sort]


def resume(targets: list[ComplexTarget], done: list[dict] | None) -> tuple[list[dict], list[ComplexTarget]]:
    if not done:
        return [], list(targets)
    pending = _pending_after(targets, done)
    if pending is None:
        return [], list(targets)
    return list(done), pending


def lookup_with_backoff(fetch, label: str):
    """Call fetch once. A failed call waits, then tries again."""

    attempts = len(_LOOKUP_BACKOFF_SECONDS) + 1
    for attempt in range(attempts):
        try:
            return fetch()
        except PlacesUnavailable:
            if attempt == attempts - 1:
                raise
            delay = _LOOKUP_BACKOFF_SECONDS[attempt]
            emit(f"retry\t{label}\t{delay:.0f}s")
            time.sleep(delay)
    raise PlacesUnavailable()
