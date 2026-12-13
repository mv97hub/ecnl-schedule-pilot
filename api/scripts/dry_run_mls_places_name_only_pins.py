#!/usr/bin/env python3
"""Dry-run Places for MLS complexes using the complex name alone.

Do not run this from the schedule cron. It reads the database and calls the
Google Places API (New) with GOOGLE_MAPS_API_KEY. The key is read from that
variable only. It is not printed and it is not written into the snapshot.
This script does not write pins. It does not change a game city, state,
venue name, field name, or score.

The full-name search sends the stored city with the complex name. A wrong
city hides the field, and a blank-city complex is searched in an inferred
home city or skipped. This script covers those rows. The query is the full
complex name and nothing else. The stored city is not sent and does not bias
the request. The city Places returns is recorded on the row. Game city and
state stay as stored.

From the api directory:

    python scripts/dry_run_mls_places_name_only_pins.py

Every MLS complex except TBD is included. City-backed rows and blank-city
groups are both searched. A hit is kept only when the place name is that
complex. A street, a trail, a town center, or a city center is not a field.
When the complex has a stored state, the Places state has to match. A blank
stored state is recorded from Places and is not itself a reason to drop the hit.

The snapshot is scripts/snapshots/mls-places-name-only-pins.json. Review it
before saving anything. This script does not save pins. A failed lookup is
retried three times, waiting 1 second, then 2, then 4. If Places is still
unavailable, that complex is recorded and the rows so far are written with
complete set to false. Run the same command again. That run continues after
the skipped complex. Delete the partial snapshot to start over.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from places_dry_run_lib import (  # noqa: E402
    ComplexTarget,
    blank,
    coordinate_text,
    counts,
    emit,
    load_partial,
    lookup_with_backoff,
    read_only,
    resume,
    status_label,
    write_snapshot,
)
from sqlalchemy.orm import Session  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.field_gaps import blank_city_groups, mls_city_complexes  # noqa: E402
from app.google_places import PlacesUnavailable, clear_city_cache, lookup_places_text, maps_api_key, place_skip_reason  # noqa: E402
from app.locations import make_venue_key  # noqa: E402
from app.places import SoccerComplexHit, states_match  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-places-name-only-pins.json"
RESUME_COMMAND = "python scripts/dry_run_mls_places_name_only_pins.py"
_COMPLETE_NOTE = (
    "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
    "Game city and state were not written. "
    "The query is the complex name alone. The stored city is not sent. "
    "hit_city is the city Places returned. "
    "A hit is kept only when the place name is that complex. "
    "A street, a trail, a town center, or a city center is not a field. "
    "When the complex has a stored state, the Places state has to match. "
    "This script does not save pins."
)


def _pin_state(value: str) -> str:
    state = blank(value).upper()
    if len(state) == 2 and state.isalpha():
        return state
    return ""


def load_targets(session: Session) -> list[ComplexTarget]:
    """Every MLS complex except TBD. Blank-city groups keep a blank stored city."""

    read_only(session)
    rows = [
        ComplexTarget(
            venue_key=row.venue_key,
            name=row.name,
            city=row.city,
            state=row.state,
            game_count=row.game_count,
        )
        for row in mls_city_complexes(session)
    ]
    seen = {row.venue_key for row in rows}
    for group in blank_city_groups(session):
        state = blank(group.state)
        key = make_venue_key(group.name, "", _pin_state(state))
        if key in seen:
            continue
        rows.append(
            ComplexTarget(
                venue_key=key,
                name=group.name,
                city="",
                state=state,
                game_count=group.game_count,
            )
        )
        seen.add(key)
    session.rollback()
    rows.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold(), row.venue_key))
    return rows


def _name_reason(target: ComplexTarget, hit: SoccerComplexHit) -> str | None:
    """None when the place name is this complex and it is not a road or a center.

    The stored city is not compared. The city Places returned is what a town
    or city center is checked against.
    """

    reason = place_skip_reason(
        {
            "name": target.name,
            "city": hit.city,
            "top_hit_name": hit.name,
            "formatted_address": hit.formatted_address,
            "geocode_kind": hit.kind,
        }
    )
    if reason == "different city":
        return None
    return reason


def _state_reason(stored_state: str, hit: SoccerComplexHit) -> str | None:
    if not stored_state.strip():
        return None
    if states_match(stored_state, hit.state):
        return None
    return "different state" if hit.state.strip() else "no state"


def record(target: ComplexTarget, hit: SoccerComplexHit | None, *, query: str, pre_skip: str = "") -> dict:
    """One complex. Coordinates stay only when the place name is the complex."""

    row = {
        "venue_key": target.venue_key,
        "name": target.name,
        "stored_city": target.city,
        "stored_state": target.state,
        "game_count": target.game_count,
        "query": query,
        "top_hit_name": "" if hit is None else hit.name,
        "formatted_address": "" if hit is None else hit.formatted_address,
        "hit_city": "" if hit is None else hit.city,
        "hit_state": "" if hit is None else hit.state,
        "latitude": None if hit is None else hit.latitude,
        "longitude": None if hit is None else hit.longitude,
        "geocode_kind": None if hit is None else hit.kind,
        "skipped": False,
    }
    if pre_skip:
        row["latitude"] = None
        row["longitude"] = None
        row["skipped"] = True
        row["skip_reason"] = pre_skip
        return row
    if hit is None:
        row["latitude"] = None
        row["longitude"] = None
        return row
    reason = _state_reason(target.state, hit)
    if reason is None:
        reason = _name_reason(target, hit)
    if reason is None:
        return row
    row["latitude"] = None
    row["longitude"] = None
    row["skipped"] = True
    row["skip_reason"] = reason
    return row


def _line(row: dict) -> str:
    return "\t".join(
        (
            status_label(row),
            blank(str(row["name"])),
            blank(str(row["stored_city"])),
            blank(str(row["stored_state"])),
            str(row["game_count"]),
            blank(str(row["top_hit_name"])),
            blank(str(row["formatted_address"])),
            blank(str(row["hit_city"])),
            blank(str(row["hit_state"])),
            coordinate_text(row["latitude"]),
            coordinate_text(row["longitude"]),
            blank(str(row.get("skip_reason") or "")),
        )
    )


def _note(rows: list[dict], *, complete: bool) -> str:
    if complete:
        return _COMPLETE_NOTE
    if rows:
        where = f"The next run continues after {blank(str(rows[-1].get('name') or ''))}."
    else:
        where = "The next run starts at the first complex."
    return (
        "Partial dry run. Places stopped before the list finished. "
        "No pins were written. Games, scores, and ECNL rows were not changed. "
        f"{where} Resume with: {RESUME_COMMAND}"
    )


def _print_stopped(rows: list[dict], snapshot_path: Path, failed: ComplexTarget) -> None:
    count = len(rows)
    noun = "complex" if count == 1 else "complexes"
    emit(
        "Places lookup unavailable for "
        f"{blank(failed.name)}, {blank(failed.city)}, {blank(failed.state)}. "
        f"Wrote a partial snapshot of {count} {noun}. No pins were written."
    )
    emit(f"Wrote {snapshot_path.resolve()}")
    if rows:
        emit(f"The next run continues after {blank(str(rows[-1].get('name') or ''))}.")
    else:
        emit("The next run starts at the first complex.")
    emit(f"Resume with: {RESUME_COMMAND}")


def dry_run(session: Session, *, sleep: float, snapshot_path: Path) -> int:
    if not maps_api_key():
        emit("GOOGLE_MAPS_API_KEY is not set. No lookup was sent. No pins were written.")
        return 1
    clear_city_cache()
    targets = load_targets(session)
    session.close()
    rows, pending = resume(targets, load_partial(snapshot_path))
    if rows:
        last = blank(str(rows[-1].get("name") or ""))
        emit(f"resuming after {last} completed={len(rows)} remaining={len(pending)}")
    emit(f"candidates={len(targets)}")
    emit(
        "status\tname\tstored_city\tstored_state\tgames\ttop_hit\taddress\thit_city\thit_state\tlatitude\tlongitude\treason"
    )
    looked_up = False
    for target in pending:
        query = blank(target.name)
        if not query:
            row = record(target, None, query="", pre_skip="no complex name")
            rows.append(row)
            emit(_line(row))
            continue
        if looked_up:
            time.sleep(max(0.0, sleep))
        looked_up = True

        def fetch(query: str = query):
            return lookup_places_text(query)

        try:
            hit = lookup_with_backoff(fetch, blank(target.name))
        except PlacesUnavailable:
            row = record(target, None, query=query, pre_skip="lookup unavailable")
            rows.append(row)
            emit(_line(row))
            write_snapshot(snapshot_path, rows, complete=False, note=_note(rows, complete=False))
            _print_stopped(rows, snapshot_path, target)
            return 1
        row = record(target, hit, query=query)
        rows.append(row)
        emit(_line(row))
    write_snapshot(snapshot_path, rows, complete=True, note=_note(rows, complete=True))
    summary = counts(rows)
    emit(
        f"candidates={summary['candidates']} hits={summary['hits']} skipped={summary['skipped']} "
        f"misses={summary['misses']}"
    )
    emit("Dry run. No pins written.")
    emit(f"Wrote {snapshot_path.resolve()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run Places using the MLS complex name alone. Does not write pins."
    )
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args(argv)
    if not maps_api_key():
        emit("GOOGLE_MAPS_API_KEY is not set. No lookup was sent. No pins were written.")
        return 1
    session = SessionLocal()
    try:
        return dry_run(session, sleep=args.sleep, snapshot_path=SNAPSHOT)
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
