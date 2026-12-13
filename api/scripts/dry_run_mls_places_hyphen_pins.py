#!/usr/bin/env python3
"""Dry-run Places for MLS complexes whose name still has a hyphen.

Do not run this from the schedule cron. It reads the database and calls the
Google Places API (New) with GOOGLE_MAPS_API_KEY. The key is read from that
variable only. It is not printed and it is not written into the snapshot.
This script does not write pins. It does not change a game city, state,
venue name, field name, or score.

The full-name search sends the whole complex name. A suffix the field-number
peel does not remove, such as "Jennings Park - Field 1/Turf" or
"Atlanta United Training Ground - 5", stays in that query and Places misses
the field. This script covers those rows. The complex list is the same
city-backed MLS list the full-name search uses. TBD is skipped. A blank city
is skipped, because this search needs the stored city. A name the peel
already shortened, such as "Davis Park - Field 1", has no hyphen left and
is skipped here. The full-name search already uses that shortened name.

From the api directory:

    python scripts/dry_run_mls_places_hyphen_pins.py

The text left of the first hyphen is the field name. "Jennings Park - Field
1/Turf" searches "Jennings Park" plus the stored city and state. The request
is biased to that city. A row with no hyphen is not sent to Places. A hit is
kept only when the place name is that shortened field, the state matches,
and the address names the stored city. A street, a trail, a town center, or
a city center is not a field.

The snapshot is scripts/snapshots/mls-places-hyphen-pins.json. Review it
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
from app.field_gaps import mls_city_complexes  # noqa: E402
from app.google_places import PlacesUnavailable, clear_city_cache, lookup_places_text, maps_api_key, place_skip_reason  # noqa: E402
from app.places import SoccerComplexHit, states_match  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-places-hyphen-pins.json"
RESUME_COMMAND = "python scripts/dry_run_mls_places_hyphen_pins.py"
_COMPLETE_NOTE = (
    "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
    "Game city and state were not written. "
    "A complex name with no hyphen is skipped and is not sent to Places. "
    "The query is the text left of the first hyphen, the stored city, and the stored state. "
    "A hit is kept only when the place name is that shortened field, the state matches, "
    "and the address names the stored city. "
    "A street, a trail, a town center, or a city center is not a field. "
    "This script does not save pins."
)


def name_left_of_hyphen(name: str) -> str | None:
    """Text left of the first hyphen. None when there is no hyphen or the left side is blank."""

    text = " ".join((name or "").replace("\xa0", " ").split())
    if "-" not in text:
        return None
    left = " ".join(text.split("-", 1)[0].split())
    return left or None


def city_state_query(name: str, city: str, state: str) -> str:
    """Shortened field, stored city, and stored state. The stored city is not dropped."""

    parts = (
        " ".join((name or "").split()),
        " ".join((city or "").split()),
        " ".join((state or "").split()),
    )
    return ", ".join(part for part in parts if part)


def load_targets(session: Session) -> list[ComplexTarget]:
    """City-backed MLS complexes. Blank-city groups and TBD stay out."""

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
    session.rollback()
    return rows


def _base(target: ComplexTarget, hit: SoccerComplexHit | None, *, search_name: str, query: str) -> dict:
    return {
        "venue_key": target.venue_key,
        "name": target.name,
        "search_name": search_name,
        "city": target.city,
        "state": target.state,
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


def _clear(row: dict, reason: str) -> dict:
    row["latitude"] = None
    row["longitude"] = None
    row["skipped"] = True
    row["skip_reason"] = reason
    return row


def _state_reason(stored_state: str, hit: SoccerComplexHit) -> str | None:
    if not stored_state.strip():
        return "no state"
    if states_match(stored_state, hit.state):
        return None
    return "different state" if hit.state.strip() else "no state"


def record(target: ComplexTarget, hit: SoccerComplexHit | None, *, search_name: str, query: str, pre_skip: str = "") -> dict:
    """One complex. Coordinates stay only when the place is the shortened field."""

    row = _base(target, hit, search_name=search_name, query=query)
    if pre_skip:
        return _clear(row, pre_skip)
    if hit is None:
        row["latitude"] = None
        row["longitude"] = None
        return row
    state_reason = _state_reason(target.state, hit)
    reason = state_reason
    if state_reason is None:
        reason = place_skip_reason(
            {
                "name": search_name,
                "city": target.city,
                "top_hit_name": hit.name,
                "formatted_address": hit.formatted_address,
                "geocode_kind": hit.kind,
            }
        )
    if reason is None:
        return row
    return _clear(row, reason)


def _line(row: dict) -> str:
    return "\t".join(
        (
            status_label(row),
            blank(str(row["name"])),
            blank(str(row["search_name"])),
            blank(str(row["city"])),
            blank(str(row["state"])),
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
        "status\tname\tsearch\tcity\tstate\tgames\ttop_hit\taddress\thit_city\thit_state\tlatitude\tlongitude\treason"
    )
    looked_up = False
    for target in pending:
        search_name = name_left_of_hyphen(target.name)
        if search_name is None:
            reason = "no hyphen" if "-" not in blank(target.name) else "no name left of the hyphen"
            row = record(target, None, search_name="", query="", pre_skip=reason)
            rows.append(row)
            emit(_line(row))
            continue
        query = city_state_query(search_name, target.city, target.state)
        if looked_up:
            time.sleep(max(0.0, sleep))
        looked_up = True

        def fetch(query: str = query, city: str = target.city, state: str = target.state):
            return lookup_places_text(query, city=city, state=state)

        try:
            hit = lookup_with_backoff(fetch, f"{blank(search_name)}\t{blank(target.city)}\t{blank(target.state)}")
        except PlacesUnavailable:
            row = record(target, None, search_name=search_name, query=query, pre_skip="lookup unavailable")
            rows.append(row)
            emit(_line(row))
            write_snapshot(snapshot_path, rows, complete=False, note=_note(rows, complete=False))
            _print_stopped(rows, snapshot_path, target)
            return 1
        row = record(target, hit, search_name=search_name, query=query)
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
        description="Dry-run Places for MLS complexes whose name still has a hyphen. Does not write pins."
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
