#!/usr/bin/env python3
"""Dry-run Places for MLS complexes using the complex name alone.

Do not run this from the schedule cron. The dry run reads the database and
calls the Google Places API (New) with GOOGLE_MAPS_API_KEY. The key is read
from that variable only. It is not printed and it is not written into the
snapshot. Without --apply, this script does not write pins. It does not
change a game city, state, venue name, field name, or score.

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
before saving anything. A failed lookup is retried three times, waiting 1
second, then 2, then 4. If Places is still unavailable, that complex is
recorded and the rows so far are written with complete set to false. Run the
same command again with no extra flags. That run continues after the skipped
complex. Delete the partial snapshot to start over.

    python scripts/dry_run_mls_places_name_only_pins.py --apply

--apply reads that finished snapshot. It does not call Places again. It saves
a pin only when the place name is that complex. A street, a trail, a town
center, a city center, another place, or a different stored state is not
saved. When the result does not name that complex, the stored coordinates are
cleared and the row is kept as a miss. A lookup that was unavailable, and a
complex with no name, are left unchanged. A partial snapshot is not applied.
The pin city and state stay the stored ones, including a blank city. Game
city and state are not written. Games, scores, and ECNL rows are not changed.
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
from app.field_gaps import blank_city_groups, mls_city_complexes  # noqa: E402
from app.google_places import PlacesUnavailable, clear_city_cache, lookup_places_text, maps_api_key, place_skip_reason  # noqa: E402
from app.locations import make_venue_key  # noqa: E402
from app.models import ScheduleGame, VenueFieldPoint  # noqa: E402
from app.places import PIN_RULE_MANUAL, PIN_RULE_MISS, SoccerComplexHit, states_match  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-places-name-only-pins.json"
RESUME_COMMAND = "python scripts/dry_run_mls_places_name_only_pins.py"
_LEAVE_REASONS = frozenset({"lookup unavailable", "no complex name"})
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


def load_targets(session: Session, *, read_only_session: bool = True) -> list[ComplexTarget]:
    """Every MLS complex except TBD. Blank-city groups keep a blank stored city."""

    if read_only_session:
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
    if read_only_session:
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


def _hit_from_row(item: dict) -> SoccerComplexHit:
    kind = item.get("geocode_kind")
    return SoccerComplexHit(
        name=str(item.get("top_hit_name") or ""),
        formatted_address=str(item.get("formatted_address") or ""),
        latitude=0.0,
        longitude=0.0,
        place_id=None,
        kind=kind if isinstance(kind, str) else "",
        state=str(item.get("hit_state") or ""),
        city=str(item.get("hit_city") or ""),
    )


def _keepable(live: ComplexTarget, item: dict) -> bool:
    """True when this result's place name is the live complex.

    A different city does not drop the hit. A stored state has to match.
    A blank stored state does not. A street, a trail, a town center, or a
    city center is not saved.
    """

    if str(item.get("skip_reason") or "") in _LEAVE_REASONS or item.get("skipped") is True:
        return False
    if _coordinate(item.get("latitude"), -90, 90) is None or _coordinate(item.get("longitude"), -180, 180) is None:
        return False
    hit = _hit_from_row(item)
    if _state_reason(live.state, hit) is not None:
        return False
    return _name_reason(live, hit) is None


def _remove_reason(live: ComplexTarget, item: dict) -> str:
    hit = _hit_from_row(item)
    state_reason = _state_reason(live.state, hit)
    if state_reason:
        return state_reason
    reason = _name_reason(live, hit)
    if reason:
        return reason
    stored = blank(str(item.get("skip_reason") or ""))
    if stored and stored != "different city":
        return stored
    return "miss"


def _write_pin(session: Session, live: ComplexTarget, latitude: float, longitude: float, now: datetime) -> str:
    pin = session.get(VenueFieldPoint, live.venue_key)
    action = "replace" if pin is not None else "save"
    city = live.city[:80]
    state = _pin_state(live.state)
    if pin is None:
        pin = VenueFieldPoint(
            venue_key=live.venue_key,
            venue_name=live.name[:160],
            city=city,
            state=state,
            status="found",
            fetched_at=now,
        )
        session.add(pin)
    pin.venue_name = live.name[:160]
    pin.city = city
    pin.state = state
    pin.status = "found"
    pin.provider = None
    pin.place_id = None
    pin.formatted_address = None
    pin.latitude = latitude
    pin.longitude = longitude
    pin.geocode_kind = "manual"
    pin.pin_rule = PIN_RULE_MANUAL
    pin.fetched_at = now
    return action


def apply_snapshot(session: Session, snapshot_path: Path) -> int:
    """Save a pin only when the place name is that complex. Does not call Places.

    A pin whose result does not name the complex has its coordinates cleared
    and is kept as a miss. A lookup that was unavailable is left as stored.
    Game city and state are not written.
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
        raise SystemExit("Snapshot has no complex list. Nothing was written.")

    before = _game_rows(session)
    current = {row.venue_key: row for row in load_targets(session, read_only_session=False)}
    saved = 0
    replaced = 0
    removed = 0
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
        if str(item.get("skip_reason") or "") in _LEAVE_REASONS:
            left += 1
            emit(f"leave\t{live.name}\t{live.city}\t{live.state}")
            continue
        if _keepable(live, item):
            latitude = _coordinate(item.get("latitude"), -90, 90)
            longitude = _coordinate(item.get("longitude"), -180, 180)
            if latitude is None or longitude is None:
                skipped_absent += 1
                continue
            action = _write_pin(session, live, latitude, longitude, now)
            if action == "replace":
                replaced += 1
            else:
                saved += 1
            emit(f"{action}\t{live.name}\t{live.city}\t{live.state}\t{latitude:.6f}\t{longitude:.6f}")
            continue
        pin = session.get(VenueFieldPoint, key)
        if pin is None:
            continue
        pin.status = "miss"
        pin.provider = None
        pin.place_id = None
        pin.formatted_address = None
        pin.latitude = None
        pin.longitude = None
        pin.geocode_kind = "miss"
        pin.pin_rule = PIN_RULE_MISS
        pin.fetched_at = now
        removed += 1
        emit(f"remove\t{live.name}\t{live.city}\t{live.state}\t{_remove_reason(live, item)}")
    session.flush()
    if _game_rows(session) != before:
        session.rollback()
        raise SystemExit("Game rows changed. Nothing was saved.")
    session.commit()
    emit(f"saved={saved} replaced={replaced} removed={removed} left={left} skipped_absent={skipped_absent}")
    if saved or replaced or removed:
        emit("Pins updated from the reviewed Places results. Games were not changed.")
    else:
        emit("No pins written. Games were not changed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Dry-run Places using the MLS complex name alone. --apply writes pins from the finished snapshot."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Save a pin when the finished snapshot names that complex. "
            "Clear a pin when it does not. Leave a lookup that was unavailable. "
            "Does not call Places. Does not change game city or state."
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
