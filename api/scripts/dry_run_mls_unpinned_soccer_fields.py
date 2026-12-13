#!/usr/bin/env python3
"""Dry-run Places for MLS fields that have no pin.

Do not run this from the schedule cron, and do not run it against production.
The dry run reads the database and calls the Google Places API (New) with
GOOGLE_MAPS_API_KEY. The key is read from that variable only. It is not
printed and it is not written into the snapshot. Without --apply, this script
does not write pins. It does not change a game city, state, venue name, field
name, or score. It does not change GET /teams.

Only MLS fields with no venue_field_point row are included. A miss row is a
pin. A manual pin is a pin. TBD is skipped. ECNL games are not read. A field
that already has a pin is not searched, replaced, or cleared.

From the api directory:

    python scripts/dry_run_mls_unpinned_soccer_fields.py

Two searches:

- No city and no state. The query is the complex name plus "soccer fields".
  The top result is the candidate.
- A city. The query is the complex name plus "soccer fields" plus that city.
  The top result is kept only when its state matches the stored state. A
  different state is dropped. A missing state does not match.

A blank-city field that already has a state is not in either search, so it
is left out. The stored city is not sent on the no-city search. Game city
and state stay as stored.

The snapshot is scripts/snapshots/mls-unpinned-soccer-fields.json. Review it
before saving anything. A failed lookup is retried three times, waiting 1
second, then 2, then 4. If Places is still unavailable, that field is
recorded and the rows so far are written with complete set to false. Run the
same command again with no extra flags. That run continues after the skipped
field. Delete the partial snapshot to start over.

    python scripts/dry_run_mls_unpinned_soccer_fields.py --apply

--apply reads that finished snapshot. It does not call Places again. It saves
a kept top result as a manual pin, and only when that field still has no pin.
A field that gained a pin after the dry run is left alone. A dropped state, a
miss, and a lookup that was unavailable are not written. A partial snapshot
is not applied. The pin city and state stay the stored ones, including a
blank city. Game city and state are not written.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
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
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.field_gaps import blank_city_groups, unpinned_mls_complexes  # noqa: E402
from app.google_places import PlacesUnavailable, clear_city_cache, lookup_places_text, maps_api_key  # noqa: E402
from app.locations import make_venue_key  # noqa: E402
from app.models import ScheduleGame, VenueFieldPoint  # noqa: E402
from app.places import PIN_RULE_MANUAL, SoccerComplexHit, states_match  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-unpinned-soccer-fields.json"
RESUME_COMMAND = "python scripts/dry_run_mls_unpinned_soccer_fields.py"
_LEAVE_REASONS = frozenset({"lookup unavailable", "no complex name"})
_COMPLETE_NOTE = (
    "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
    "Game city and state were not written. "
    "Only MLS fields with no pin are included. A field that already has a pin is not searched. "
    "A field with no city and no state is searched as the complex name plus soccer fields. "
    "The top result is the candidate. "
    "A field with a city is searched as the complex name plus soccer fields plus the city. "
    "That top result is kept only when its state matches the stored state. "
    "A different state is dropped. "
    "This script does not save pins."
)


def soccer_fields_query(name: str, city: str) -> str:
    """Complex name plus "soccer fields", and the city when the field has one."""

    label = blank(name)
    place = blank(city)
    if place:
        return f"{label} soccer fields {place}"
    return f"{label} soccer fields"


def _pin_state(value: str) -> str:
    state = blank(value).upper()
    if len(state) == 2 and state.isalpha():
        return state
    return ""


def _has_stored_state(session: Session, game_ids: tuple[int, ...]) -> bool:
    """True when any game in the group stored a state."""

    if not game_ids:
        return False
    states = session.scalars(select(ScheduleGame.state).where(ScheduleGame.id.in_(game_ids))).all()
    return any(blank(state or "") for state in states)


def load_targets(session: Session, *, read_only_session: bool = True) -> list[ComplexTarget]:
    """MLS fields with no pin that match one of the two searches.

    A city-backed field with no pin uses the city search. A field with no
    city and no state uses the name search. A blank-city field that has a
    state is left out. A venue_field_point row, including a miss, is a pin.
    """

    if read_only_session:
        read_only(session)
    pin_keys = set(session.scalars(select(VenueFieldPoint.venue_key)).all())
    rows = [
        ComplexTarget(
            venue_key=row.venue_key,
            name=row.name,
            city=row.city,
            state=row.state,
            game_count=row.game_count,
        )
        for row in unpinned_mls_complexes(session)
        if row.venue_key not in pin_keys and blank(row.city)
    ]
    for group in blank_city_groups(session):
        if blank(group.state) or _has_stored_state(session, group.game_ids):
            continue
        key = make_venue_key(group.name, "", "")
        if key in pin_keys or not blank(group.name):
            continue
        rows.append(
            ComplexTarget(
                venue_key=key,
                name=group.name,
                city="",
                state="",
                game_count=group.game_count,
            )
        )
    if read_only_session:
        session.rollback()
    rows.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold(), row.venue_key))
    return rows


def _state_reason(stored_state: str, hit: SoccerComplexHit) -> str | None:
    """None when the Places state matches. A missing state does not match."""

    if states_match(stored_state, hit.state):
        return None
    return "different state" if hit.state.strip() else "no state"


def record(target: ComplexTarget, hit: SoccerComplexHit | None, *, query: str, pre_skip: str = "") -> dict:
    """One field. A city field keeps coordinates only when the state matches."""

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
        return row
    if blank(target.city):
        reason = _state_reason(target.state, hit)
        if reason is not None:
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
            blank(str(row["query"])),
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
        where = "The next run starts at the first field."
    return (
        "Partial dry run. Places stopped before the list finished. "
        "No pins were written. Games, scores, and ECNL rows were not changed. "
        f"{where} Resume with: {RESUME_COMMAND}"
    )


def _print_stopped(rows: list[dict], snapshot_path: Path, failed: ComplexTarget) -> None:
    count = len(rows)
    noun = "field" if count == 1 else "fields"
    emit(
        "Places lookup unavailable for "
        f"{blank(failed.name)}, {blank(failed.city)}, {blank(failed.state)}. "
        f"Wrote a partial snapshot of {count} {noun}. No pins were written."
    )
    emit(f"Wrote {snapshot_path.resolve()}")
    if rows:
        emit(f"The next run continues after {blank(str(rows[-1].get('name') or ''))}.")
    else:
        emit("The next run starts at the first field.")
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
        "status\tname\tstored_city\tstored_state\tgames\tquery\ttop_hit\taddress\t"
        "hit_city\thit_state\tlatitude\tlongitude\treason"
    )
    looked_up = False
    for target in pending:
        query = soccer_fields_query(target.name, target.city)
        if not blank(target.name):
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


def _game_rows(session: Session) -> list[tuple]:
    return list(
        session.execute(
            select(
                ScheduleGame.id,
                ScheduleGame.venue_name,
                ScheduleGame.city,
                ScheduleGame.state,
                ScheduleGame.field_name,
                ScheduleGame.home_score,
                ScheduleGame.away_score,
                ScheduleGame.source,
            ).order_by(ScheduleGame.id)
        ).all()
    )


def _coordinate(value: object, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number < low or number > high:
        return None
    return number


def _keepable(live: ComplexTarget, item: dict) -> bool:
    """True when this reviewed top result can be saved onto a field with no pin."""

    if str(item.get("skip_reason") or "") or item.get("skipped") is True:
        return False
    if _coordinate(item.get("latitude"), -90, 90) is None or _coordinate(item.get("longitude"), -180, 180) is None:
        return False
    if blank(live.city):
        hit_state = str(item.get("hit_state") or "")
        if not states_match(live.state, hit_state):
            return False
    elif blank(live.state):
        return False
    return True


def _save_pin(session: Session, live: ComplexTarget, latitude: float, longitude: float, now: datetime) -> bool:
    """Insert one manual pin. An existing pin is left unchanged."""

    if session.get(VenueFieldPoint, live.venue_key) is not None:
        return False
    session.add(
        VenueFieldPoint(
            venue_key=live.venue_key,
            venue_name=live.name[:160],
            city=live.city[:80],
            state=_pin_state(live.state),
            status="found",
            provider=None,
            place_id=None,
            formatted_address=None,
            latitude=latitude,
            longitude=longitude,
            geocode_kind="manual",
            pin_rule=PIN_RULE_MANUAL,
            fetched_at=now,
        )
    )
    return True


def apply_snapshot(session: Session, snapshot_path: Path) -> int:
    """Save kept top results as manual pins. Does not call Places.

    A field that already has a pin is not replaced or cleared. Game city and
    state are not written.
    """

    if not snapshot_path.is_file():
        raise SystemExit(f"No snapshot at {snapshot_path}. Run the dry-run first. Nothing was written.")
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("complete") is not True:
        raise SystemExit(
            "Snapshot is incomplete. A partial snapshot is not applied. Run the dry-run again. Nothing was written."
        )
    complexes = payload.get("complexes")
    if not isinstance(complexes, list):
        raise SystemExit("Snapshot has no field list. Nothing was written.")

    before = _game_rows(session)
    current = {row.venue_key: row for row in load_targets(session, read_only_session=False)}
    saved = 0
    left = 0
    skipped_absent = 0
    now = datetime.now(UTC)
    for item in complexes:
        if not isinstance(item, dict):
            skipped_absent += 1
            continue
        key = str(item.get("venue_key") or "")
        live = current.get(key)
        if live is None:
            skipped_absent += 1
            continue
        if session.get(VenueFieldPoint, key) is not None:
            left += 1
            emit(f"leave\t{live.name}\t{live.city}\t{live.state}\talready pinned")
            continue
        if str(item.get("skip_reason") or "") in _LEAVE_REASONS:
            left += 1
            emit(f"leave\t{live.name}\t{live.city}\t{live.state}")
            continue
        if not _keepable(live, item):
            continue
        latitude = _coordinate(item.get("latitude"), -90, 90)
        longitude = _coordinate(item.get("longitude"), -180, 180)
        if latitude is None or longitude is None:
            skipped_absent += 1
            continue
        if not _save_pin(session, live, latitude, longitude, now):
            left += 1
            emit(f"leave\t{live.name}\t{live.city}\t{live.state}\talready pinned")
            continue
        saved += 1
        emit(f"save\t{live.name}\t{live.city}\t{live.state}\t{latitude:.6f}\t{longitude:.6f}")
    session.flush()
    if _game_rows(session) != before:
        session.rollback()
        raise SystemExit("Game rows changed. Nothing was saved.")
    session.commit()
    emit(f"saved={saved} left={left} skipped_absent={skipped_absent}")
    if saved:
        emit("Pins saved from the reviewed Places results. Games were not changed.")
    else:
        emit("No pins written. Games were not changed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Dry-run Places for MLS fields that have no pin. "
            "--apply writes manual pins from the finished snapshot."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Save a kept top result as a manual pin when that field still has no pin. "
            "Does not call Places. Does not replace or clear an existing pin. "
            "Does not change game city or state."
        ),
    )
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args(argv)
    if args.apply:
        session = SessionLocal()
        try:
            return apply_snapshot(session, SNAPSHOT)
        finally:
            session.close()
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
