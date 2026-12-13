#!/usr/bin/env python3
"""Redo MLS Next pins from the complex name plus "soccer fields".

Do not run this from the schedule cron, and do not point it at production.
The dry run reads MLS games (source mls-assist) and calls the Google Places
API (New) with GOOGLE_MAPS_API_KEY. The key is read from that variable only.
It is not printed and it is not written into the snapshot. Without --apply,
this script does not write pins. It does not change a game city, state,
venue name, field name, or score. It does not change GET /teams.

ECNL and athleteone fields are not searched. A pin whose venue key is also
used by an athleteone game is not replaced and is not cleared.

Each distinct MLS complex name is one search. Field numbers are stripped, so
Field 1 and Field 2 are one name. TBD is skipped. The stored city and the
stored state are not sent and do not bias the request. The text is the
complex name plus the words "soccer fields". The first place Places returns
is kept, including a street or a place in another state.

From the api directory:

    python scripts/dry_run_mls_soccer_fields_pins.py

The snapshot is scripts/snapshots/mls-places-soccer-fields-pins.json. A
checkpoint is written every 100 fields with complete set to false. A failed
lookup is retried three times, waiting 1 second, then 2, then 4. If Places
is still unavailable, that field is saved and the rows so far are written
with complete set to false. Run the same command again with no extra flags.
That run continues after the last saved field. Delete the partial snapshot
to start over.

    python scripts/dry_run_mls_soccer_fields_pins.py --apply

--apply reads a finished snapshot. It does not call Places again. It
replaces each MLS-only pin for that complex with the top result, saved as a
manual pin. A partial snapshot is not applied. A miss, and a lookup that was
unavailable, leaves the stored pin as it is. Nothing is cleared. Game city,
state, venue name, and field name are not written. An athleteone pin is not
written.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from places_dry_run_lib import (  # noqa: E402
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
from app.google_places import PlacesUnavailable, clear_city_cache, lookup_places_text, maps_api_key  # noqa: E402
from app.locations import clean_venue_for_geocoding, make_venue_key  # noqa: E402
from app.models import ScheduleGame, VenueFieldPoint  # noqa: E402
from app.places import PIN_RULE_MANUAL, SoccerComplexHit  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-places-soccer-fields-pins.json"
RESUME_COMMAND = "python scripts/dry_run_mls_soccer_fields_pins.py"
CHECKPOINT_EVERY = 100
MLS_SOURCE = "mls-assist"
_LEAVE_REASONS = frozenset({"lookup unavailable", "no complex name"})
_COMPLETE_NOTE = (
    "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
    "Game city, state, venue name, and field name were not written. "
    "The query is the complex name plus the words soccer fields. "
    "The stored city and the stored state are not sent. "
    "The top Places result is kept. "
    "An athleteone pin is not searched, replaced, or cleared. "
    "This script does not save pins."
)


@dataclass(frozen=True)
class FieldPin:
    """One MLS venue key that does not belong to an athleteone game."""

    venue_key: str
    name: str
    city: str
    state: str


@dataclass(frozen=True)
class NameTarget:
    """One distinct MLS complex name. City and state are blank on purpose.

    ``venue_key`` is the folded name, so a checkpoint can resume by name.
    ``pins`` are the MLS-only venue keys that --apply may replace.
    """

    venue_key: str
    name: str
    city: str
    state: str
    game_count: int
    pins: tuple[FieldPin, ...]


@dataclass
class _PinBuild:
    names: Counter[str] = field(default_factory=Counter)
    cities: Counter[str] = field(default_factory=Counter)
    states: Counter[str] = field(default_factory=Counter)
    games: int = 0


@dataclass
class _NameBuild:
    names: Counter[str] = field(default_factory=Counter)
    pins: dict[str, _PinBuild] = field(default_factory=dict)
    games: int = 0


def soccer_fields_query(name: str) -> str:
    """Complex name plus the words soccer fields. City and state are not added."""

    text = blank(name)
    if not text:
        return ""
    return f"{text} soccer fields"


def _place(city: str, state: str) -> tuple[str, str]:
    city_text = " ".join((city or "").replace("\xa0", " ").split())
    state_text = " ".join((state or "").replace("\xa0", " ").split()).upper()
    return city_text, state_text


def _pin_state(value: str) -> str:
    state = blank(value).upper()
    if len(state) == 2 and state.isalpha():
        return state
    return ""


def _most(counter: Counter[str], fallback: str = "") -> str:
    if not counter:
        return fallback
    return sorted(counter.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[0][0]


def _protected_keys(session: Session) -> set[str]:
    """Venue keys used by any game that is not MLS Next.

    Those pins are ECNL or athleteone. This script does not search them,
    replace them, or clear them.
    """

    rows = session.execute(
        select(ScheduleGame.venue_name, ScheduleGame.city, ScheduleGame.state).where(ScheduleGame.source != MLS_SOURCE)
    ).all()
    keys: set[str] = set()
    for row in rows:
        name = clean_venue_for_geocoding(row.venue_name or "")
        if not name:
            continue
        city, state = _place(row.city or "", row.state or "")
        keys.add(make_venue_key(name, city, state))
    return keys


def load_targets(session: Session, *, read_only_session: bool = True) -> list[NameTarget]:
    """One row per distinct MLS complex name, ignoring stored city and state.

    A venue key shared with an athleteone game is left out. A name whose
    every key is shared is left out, so it is not sent to Places. TBD is
    skipped. Nothing is written.
    """

    if read_only_session:
        read_only(session)
    protected = _protected_keys(session)
    rows = session.execute(
        select(ScheduleGame.venue_name, ScheduleGame.city, ScheduleGame.state).where(ScheduleGame.source == MLS_SOURCE)
    ).all()
    groups: dict[str, _NameBuild] = {}
    for row in rows:
        name = clean_venue_for_geocoding(row.venue_name or "")
        if not name or name.casefold() == "tbd":
            continue
        city, state = _place(row.city or "", row.state or "")
        key = make_venue_key(name, city, state)
        if key in protected:
            continue
        group = groups.get(name.casefold())
        if group is None:
            group = _NameBuild()
            groups[name.casefold()] = group
        group.names[name] += 1
        group.games += 1
        pin = group.pins.get(key)
        if pin is None:
            pin = _PinBuild()
            group.pins[key] = pin
        pin.names[name] += 1
        pin.cities[city] += 1
        if state:
            pin.states[state] += 1
        pin.games += 1
    targets: list[NameTarget] = []
    for group in groups.values():
        if not group.pins:
            continue
        display = _most(group.names)
        if not display or display.casefold() == "tbd":
            continue
        pins = tuple(
            FieldPin(
                venue_key=key,
                name=_most(pin.names, display)[:160],
                city=_most(pin.cities)[:80],
                state=_pin_state(_most(pin.states)),
            )
            for key, pin in sorted(group.pins.items(), key=lambda item: item[0])
        )
        targets.append(
            NameTarget(
                venue_key=display.casefold(),
                name=display,
                city="",
                state="",
                game_count=group.games,
                pins=pins,
            )
        )
    if read_only_session:
        session.rollback()
    targets.sort(key=lambda item: (item.name.casefold(), item.venue_key))
    return targets


def record(target: NameTarget, hit: SoccerComplexHit | None, *, query: str, pre_skip: str = "") -> dict:
    """One complex. The top result is kept. City and state are not reasons to drop it."""

    row = {
        "venue_key": target.venue_key,
        "name": target.name,
        "game_count": target.game_count,
        "query": query,
        "pins": [
            {"venue_key": pin.venue_key, "city": pin.city, "state": pin.state}
            for pin in target.pins
        ],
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


def _line(row: dict) -> str:
    return "\t".join(
        (
            status_label(row),
            blank(str(row["name"])),
            str(row["game_count"]),
            str(len(row.get("pins") or [])),
            blank(str(row["top_hit_name"])),
            blank(str(row["formatted_address"])),
            blank(str(row["hit_city"])),
            blank(str(row["hit_state"])),
            coordinate_text(row["latitude"]),
            coordinate_text(row["longitude"]),
            blank(str(row.get("skip_reason") or "")),
        )
    )


def _note(rows: list[dict], *, complete: bool, stopped: bool) -> str:
    if complete:
        return _COMPLETE_NOTE
    if rows:
        where = f"The next run continues after {blank(str(rows[-1].get('name') or ''))}."
    else:
        where = "The next run starts at the first complex."
    why = "Places stopped before the list finished." if stopped else "Checkpoint. The list is not finished."
    return (
        f"Partial dry run. {why} "
        "No pins were written. Games, scores, and ECNL rows were not changed. "
        f"{where} Resume with: {RESUME_COMMAND}"
    )


def _save_partial(path: Path, rows: list[dict], *, stopped: bool) -> None:
    write_snapshot(path, rows, complete=False, note=_note(rows, complete=False, stopped=stopped))


def _print_stopped(rows: list[dict], snapshot_path: Path, failed: NameTarget) -> None:
    count = len(rows)
    noun = "field" if count == 1 else "fields"
    emit(
        "Places lookup unavailable for "
        f"{blank(failed.name)}. "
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
    pending_list = list(pending)
    if rows:
        last = blank(str(rows[-1].get("name") or ""))
        emit(f"resuming after {last} completed={len(rows)} remaining={len(pending_list)}")
    emit(f"candidates={len(targets)}")
    emit(
        "status\tname\tgames\tpins\ttop_hit\taddress\thit_city\thit_state\tlatitude\tlongitude\treason"
    )
    looked_up = False
    for index, target in enumerate(pending_list):
        query = soccer_fields_query(target.name)
        if not query:
            row = record(target, None, query="", pre_skip="no complex name")
            rows.append(row)
            emit(_line(row))
        else:
            if looked_up:
                time.sleep(max(0.0, sleep))
            looked_up = True

            def fetch(query: str = query) -> SoccerComplexHit | None:
                return lookup_places_text(query)

            try:
                hit = lookup_with_backoff(fetch, blank(target.name))
            except PlacesUnavailable:
                row = record(target, None, query=query, pre_skip="lookup unavailable")
                rows.append(row)
                emit(_line(row))
                _save_partial(snapshot_path, rows, stopped=True)
                _print_stopped(rows, snapshot_path, target)
                return 1
            row = record(target, hit, query=query)
            rows.append(row)
            emit(_line(row))
        more = index + 1 < len(pending_list)
        if more and len(rows) % CHECKPOINT_EVERY == 0:
            _save_partial(snapshot_path, rows, stopped=False)
            emit(f"checkpoint\t{len(rows)}\tnext run continues after {blank(target.name)}")
    write_snapshot(snapshot_path, rows, complete=True, note=_note(rows, complete=True, stopped=False))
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


def _keep_coordinates(item: dict) -> tuple[float, float] | None:
    """Top-result coordinates, or None when this row must leave the pin alone."""

    if str(item.get("skip_reason") or "") in _LEAVE_REASONS or item.get("skipped") is True:
        return None
    latitude = _coordinate(item.get("latitude"), -90, 90)
    longitude = _coordinate(item.get("longitude"), -180, 180)
    if latitude is None or longitude is None:
        return None
    return latitude, longitude


def _pin_tuple(row: VenueFieldPoint) -> tuple:
    return (
        row.venue_name,
        row.city,
        row.state,
        row.status,
        row.latitude,
        row.longitude,
        row.pin_rule,
        row.geocode_kind,
        row.provider,
        row.place_id,
        row.formatted_address,
    )


def _pin_rows(session: Session) -> dict[str, tuple]:
    rows = session.scalars(select(VenueFieldPoint).order_by(VenueFieldPoint.venue_key)).all()
    return {row.venue_key: _pin_tuple(row) for row in rows}


def _replace_pin(session: Session, pin: FieldPin, latitude: float, longitude: float, now: datetime) -> str:
    """Save the top result as a manual pin. An existing name, city, and state stay."""

    row = session.get(VenueFieldPoint, pin.venue_key)
    action = "replace" if row is not None else "save"
    if row is None:
        row = VenueFieldPoint(
            venue_key=pin.venue_key,
            venue_name=pin.name[:160],
            city=pin.city[:80],
            state=_pin_state(pin.state),
            status="found",
            fetched_at=now,
        )
        session.add(row)
    row.status = "found"
    row.latitude = latitude
    row.longitude = longitude
    row.provider = None
    row.place_id = None
    row.formatted_address = None
    row.geocode_kind = "manual"
    row.pin_rule = PIN_RULE_MANUAL
    row.fetched_at = now
    return action


def _targets_by_key(targets: list[NameTarget]) -> dict[str, NameTarget]:
    found: dict[str, NameTarget] = {}
    for target in targets:
        found[target.venue_key] = target
        found.setdefault(target.name.casefold(), target)
    return found


def apply_snapshot(session: Session, snapshot_path: Path) -> int:
    """Replace MLS-only pins from a finished snapshot. Does not call Places.

    A partial snapshot is refused. A miss is left as stored. An athleteone
    pin is left as stored. Game city, state, venue name, and field name are
    not written.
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

    protected = _protected_keys(session)
    current = _targets_by_key(load_targets(session, read_only_session=False))
    before_games = _game_rows(session)
    before_pins = _pin_rows(session)
    saved = 0
    replaced = 0
    left = 0
    skipped_absent = 0
    written: set[str] = set()
    now = datetime.now(UTC)
    for item in complexes:
        if not isinstance(item, dict):
            skipped_absent += 1
            continue
        key = str(item.get("venue_key") or "")
        live = current.get(key) or current.get(str(item.get("name") or "").casefold())
        if live is None:
            skipped_absent += 1
            continue
        coords = _keep_coordinates(item)
        if coords is None:
            left += 1
            emit(f"leave\t{blank(live.name)}")
            continue
        latitude, longitude = coords
        for pin in live.pins:
            if pin.venue_key in protected or pin.venue_key in written:
                left += 1
                emit(f"skip\t{blank(live.name)}\tECNL pin left unchanged")
                continue
            action = _replace_pin(session, pin, latitude, longitude, now)
            written.add(pin.venue_key)
            if action == "replace":
                replaced += 1
            else:
                saved += 1
            emit(f"{action}\t{blank(live.name)}\t{blank(pin.city)}\t{blank(pin.state)}\t{latitude:.6f}\t{longitude:.6f}")
    session.flush()
    if _game_rows(session) != before_games:
        session.rollback()
        raise SystemExit("Game rows changed. Nothing was saved.")
    after_pins = _pin_rows(session)
    for key, row in before_pins.items():
        if key in written:
            if key in protected or after_pins[key][:3] != row[:3]:
                session.rollback()
                raise SystemExit("A stored field name, city, or state would have changed. Nothing was saved.")
            continue
        if after_pins.get(key) != row:
            session.rollback()
            raise SystemExit("An ECNL pin would have changed. Nothing was saved.")
    for key in after_pins:
        if key not in before_pins and (key not in written or key in protected):
            session.rollback()
            raise SystemExit("An unexpected pin would have been saved. Nothing was saved.")
    if written & protected:
        session.rollback()
        raise SystemExit("An ECNL pin would have changed. Nothing was saved.")
    session.commit()
    emit(f"saved={saved} replaced={replaced} left={left} skipped_absent={skipped_absent}")
    if saved or replaced:
        emit("Pins updated from the reviewed Places results. Games were not changed. ECNL pins were not changed.")
    else:
        emit("No pins written. Games were not changed. ECNL pins were not changed.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Dry-run Places for each MLS complex name plus soccer fields. "
            "--apply writes manual pins from the finished snapshot."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Replace each MLS-only pin with the top result from the finished snapshot. "
            "A partial snapshot is not applied. Does not call Places. "
            "Does not change game city, state, venue name, or field name. "
            "Does not change an ECNL pin."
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
