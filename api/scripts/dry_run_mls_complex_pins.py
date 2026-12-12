#!/usr/bin/env python3
"""Look up MLS complexes that have a city and no pin. Dry-run unless --apply.

Do not run this from the schedule cron. The dry-run reads the database and
calls Geoapify with GEOAPIFY_API_KEY. It does not write pins, and it does not
change a game city, venue name, field name, or score. The key is not printed
and is not written into the snapshot. Pins already stored are left as they are.

From the api directory:

    python scripts/dry_run_mls_complex_pins.py

Each selected complex is one MLS place: field numbers are stripped, TBD is
skipped, and any venue_field_point row is skipped. A miss row is a pin row.
A manual pin is a pin row. The text query is the complex name, city, state,
and the word soccer. The request is biased to that city. The first result is
the top hit. It is kept only when its state matches the complex state. A full
state name and a two-letter code match. A hit with no state, or a different
state, is printed as skipped and is not a saveable pin. That state check is
unchanged.

A hit in the right state is still skipped when the geocoded place is not that
complex. The place name has to be the complex or field, and the address has to
name this city. A street, a trail, a town center, or a city center is not a
field. That hit is not a saveable pin. A miss stays a miss.

The snapshot is scripts/snapshots/mls-unpinned-complex-soccer.json. Review it
before saving anything. A failed lookup is retried three times, waiting 1
second, then 2, then 4. If Geoapify is still unavailable, that complex is
recorded as skipped (lookup unavailable) and is not a saveable pin. Every
complex through that skip is written with complete set to false, and the
script prints how to resume. Run the same command again with no extra flags.
That run continues after the skipped complex and does not look it up again.
Delete the partial snapshot to start over.

    python scripts/dry_run_mls_complex_pins.py --apply

--apply reads a finished snapshot and saves each kept hit the same way an
admin manual pin is saved: pin_rule manual, so a later lookup does not replace
it. It does not call Geoapify again. It does not write a skipped hit, including
a lookup that was recorded as skipped. It also leaves a hit unpinned when the
place is a street, a trail, a town center, a city center, another town, or a
different place, even when that row was stored with coordinates. Misses and
out-of-state hits stay unpinned. It does not change games, scores, or ECNL
rows. A complex that gained a pin row after the dry-run is left alone. A
partial snapshot is not applied.

A snapshot applied before that name check can already hold those pins. The
snapshot file is not required. These commands read the manual pins stored
for MLS complexes that have a city, and ask Geoapify for the place at each
saved coordinate. That is a reverse lookup, not the complex text search, and
it does not write a snapshot. Do not run the dry-run to recreate the file.

    python scripts/dry_run_mls_complex_pins.py --drop-failed
    python scripts/dry_run_mls_complex_pins.py --drop-failed --apply

--drop-failed lists each saved manual pin whose place is a street, a trail,
a town center, a city center, or a place that is not that complex in that
city. Nothing is deleted. With --apply, those pins are deleted. A pin that
names the field stays. A place in a different state stays, including one
that also fails the name check. That state check is the same one --apply
uses. Misses, admin pins, and blank-city pins stay. Games, scores, and ECNL
rows are not changed. The blank-city snapshot is not read.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.field_gaps import GapComplex, blank_city_groups, mls_city_complexes, unpinned_mls_complexes
from app.models import ScheduleGame, VenueFieldPoint
from app.places import (
    PIN_RULE_MANUAL,
    PlacesUnavailable,
    SoccerComplexHit,
    lookup_soccer_complex,
    miles_between,
    names_match,
    reverse_geocode_place,
    soccer_complex_query,
    state_code,
    states_match,
)

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-unpinned-complex-soccer.json"
RESUME_COMMAND = "python scripts/dry_run_mls_complex_pins.py"
DROP_COMMAND = "python scripts/dry_run_mls_complex_pins.py --drop-failed --apply"
# A reverse result farther than this is not the saved pin.
_PIN_PLACE_MILES = 0.25
_LOOKUP_BACKOFF_SECONDS = (1.0, 2.0, 4.0)
_SECRET_MARKERS = ("apikey", "api_key", "authorization", "password", "geoapify_api_key", "database_url", "bearer")
_COMPLETE_NOTE = (
    "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
    "A skipped hit is a different state, or no state, and is not a saveable pin. "
    "A hit whose place is a street, trail, town center, or city center, or whose "
    "place name is not this complex in this city, is not a saveable pin. "
    "A skipped lookup was unavailable after retries and is not a saveable pin. "
    "--apply saves a kept hit as a manual pin and does not call Geoapify again."
)
# A trailing word that means the geocoded place is a road or a trail, not a field.
_ROAD_SUFFIXES = frozenset(
    {
        "street",
        "st",
        "road",
        "rd",
        "drive",
        "dr",
        "lane",
        "ln",
        "trail",
        "trails",
        "trl",
        "circle",
        "cir",
        "court",
        "ct",
        "avenue",
        "ave",
        "boulevard",
        "blvd",
        "way",
        "highway",
        "hwy",
        "parkway",
        "pkwy",
        "terrace",
        "ter",
        "loop",
        "path",
        "pike",
        "alley",
        "aly",
        "crossing",
        "row",
        "trace",
        "pass",
        "route",
        "rte",
        "place",
        "pl",
    }
)
_CARDINALS = frozenset({"n", "s", "e", "w", "north", "south", "east", "west", "ne", "nw", "se", "sw"})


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


def _read_only(session: Session) -> None:
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.connection().exec_driver_sql("SET TRANSACTION READ ONLY")


def _blank(value: str) -> str:
    return " ".join((value or "").replace("\t", " ").replace("\n", " ").split())


def _fold(value: str) -> str:
    cleaned = "".join(ch if ch.isalnum() else " " for ch in (value or "").casefold())
    return " ".join(cleaned.split())


def _is_street_or_trail(place_name: str) -> bool:
    """True when the geocoded place is a road or a trail."""

    tokens = _fold(place_name).split()
    if not tokens:
        return False
    if tokens[-1] in _ROAD_SUFFIXES:
        return True
    if tokens[-1].isdigit() and any(token in _ROAD_SUFFIXES for token in tokens[:-1]):
        return True
    return any(token.isdigit() for token in tokens) and tokens[-1] in _CARDINALS


def _is_town_or_city_center(place_name: str, city: str, kind: str) -> bool:
    """True when the geocoded place is the town or the city, not a field."""

    if kind.casefold() == "city":
        return True
    folded = _fold(place_name)
    if not folded:
        return False
    city_folded = _fold(city)
    if city_folded and folded == city_folded:
        return True
    return any(phrase in folded for phrase in ("town center", "city center", "town centre", "city centre"))


def _address_has_city(city: str, formatted_address: str) -> bool:
    """True when a comma-separated address part names this city."""

    city_norm = _fold(city)
    if not city_norm:
        return False
    for part in (formatted_address or "").split(","):
        text = _fold(part)
        if text == city_norm:
            return True
        if not text.startswith(city_norm + " "):
            continue
        rest = text[len(city_norm) + 1 :]
        first = rest.split()[0] if rest else ""
        if first.isdigit() or state_code(first) is not None:
            return True
    return False


def _place_skip_reason(item: dict) -> str | None:
    """Why this geocoded place is not the complex. None when it is the field.

    The place name has to be this complex, and the address has to name its
    city. A street, a trail, a town center, or a city center is not a field.
    """

    place = str(item.get("top_hit_name") or "")
    city = str(item.get("city") or "")
    kind = item.get("geocode_kind")
    kind_text = kind if isinstance(kind, str) else ""
    if _is_street_or_trail(place):
        return "street or trail"
    if _is_town_or_city_center(place, city, kind_text):
        return "town or city center"
    if not names_match(str(item.get("name") or ""), place):
        return "different place"
    if not _address_has_city(city, str(item.get("formatted_address") or "")):
        return "different city"
    return None


def _record(complex_row: GapComplex, hit: SoccerComplexHit | None) -> dict:
    state_ok = hit is not None and states_match(complex_row.state, hit.state)
    row = {
        "venue_key": complex_row.venue_key,
        "name": complex_row.name,
        "city": complex_row.city,
        "state": complex_row.state,
        "game_count": complex_row.game_count,
        "query": soccer_complex_query(complex_row.name, complex_row.city, complex_row.state),
        "top_hit_name": "" if hit is None else hit.name,
        "formatted_address": "" if hit is None else hit.formatted_address,
        "hit_state": "" if hit is None else hit.state,
        "latitude": None if hit is None else hit.latitude,
        "longitude": None if hit is None else hit.longitude,
        "geocode_kind": None if hit is None else hit.kind,
        "skipped": False,
    }
    reason = _place_skip_reason(row) if state_ok else None
    save = state_ok and reason is None
    if not save:
        row["latitude"] = None
        row["longitude"] = None
    row["skipped"] = hit is not None and not save
    if reason:
        row["skip_reason"] = reason
    return row


def _unavailable_record(complex_row: GapComplex) -> dict:
    """A lookup that stayed down. Skipped, with no pin, so resume moves past it."""

    row = _record(complex_row, None)
    row["skipped"] = True
    row["skip_reason"] = "lookup unavailable"
    return row


def _skipped_line(row: dict) -> str:
    fields = [
        "skipped",
        _blank(row["name"]),
        _blank(row["city"]),
        _blank(row["state"]),
        str(row["game_count"]),
        _blank(row["top_hit_name"]),
        _blank(row["formatted_address"]),
        _blank(row["hit_state"]),
    ]
    reason = _blank(str(row.get("skip_reason") or ""))
    if reason:
        fields.append(reason)
    return "\t".join(fields)


def _line(row: dict) -> str:
    latitude = "" if row["latitude"] is None else f"{row['latitude']:.6f}"
    longitude = "" if row["longitude"] is None else f"{row['longitude']:.6f}"
    return "\t".join(
        (
            _blank(row["name"]),
            _blank(row["city"]),
            _blank(row["state"]),
            str(row["game_count"]),
            _blank(row["top_hit_name"]),
            _blank(row["formatted_address"]),
            latitude,
            longitude,
        )
    )


def _note(rows: list[dict], *, complete: bool) -> str:
    if complete:
        return _COMPLETE_NOTE
    if rows:
        last = _blank(str(rows[-1].get("name") or ""))
        where = f"The next run continues after {last}."
    else:
        where = "The next run starts at the first complex."
    return (
        "Partial dry run. Geoapify stopped before the list finished. "
        "No pins were written. Games, scores, and ECNL rows were not changed. "
        f"{where} Resume with: {RESUME_COMMAND}"
    )


def _payload(rows: list[dict], *, complete: bool) -> dict:
    hits = sum(1 for row in rows if row["latitude"] is not None and row["longitude"] is not None and not row["skipped"])
    skipped = sum(1 for row in rows if row["skipped"])
    return {
        "captured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "complete": complete,
        "dry_run": True,
        "provider": "geoapify",
        "note": _note(rows, complete=complete),
        "counts": {"candidates": len(rows), "hits": hits, "skipped": skipped, "misses": len(rows) - hits - skipped},
        "complexes": rows,
    }


def _reject_secrets(payload: dict, text: str) -> None:
    secret = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if secret and secret in text:
        raise SystemExit("Snapshot would contain the Geoapify key. Nothing was written.")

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


def write_snapshot(path: Path, rows: list[dict], *, complete: bool = True) -> None:
    payload = _payload(rows, complete=complete)
    text = json.dumps(payload, indent=2) + "\n"
    _reject_secrets(payload, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def collect_unpinned(session: Session) -> list[GapComplex]:
    """Read the candidate list and leave the transaction unchanged."""

    _read_only(session)
    rows = unpinned_mls_complexes(session)
    session.rollback()
    return rows


def _sort_key(name: str, state: str, city: str) -> tuple[str, str, str]:
    return (name.casefold(), state, city.casefold())


def _load_partial(path: Path) -> list[dict] | None:
    """Rows already finished in an incomplete snapshot.

    None means start at the first complex: there is no snapshot, the snapshot
    is finished, or the file is not a partial complex list. A finished
    snapshot is replaced by a fresh run.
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


def _pending_after(complexes: list[GapComplex], done: list[dict]) -> list[GapComplex] | None:
    """Complexes after the last completed row.

    None means the last row cannot be placed, so the caller starts over
    without merging those rows.
    """

    last = done[-1]
    last_key = str(last.get("venue_key") or "")
    if last_key:
        for index, row in enumerate(complexes):
            if row.venue_key == last_key:
                return list(complexes[index + 1 :])
    name = str(last.get("name") or "")
    if not name and not last_key:
        return None
    last_sort = _sort_key(name, str(last.get("state") or ""), str(last.get("city") or ""))
    return [row for row in complexes if _sort_key(row.name, row.state, row.city) > last_sort]


def _resume(complexes: list[GapComplex], done: list[dict] | None) -> tuple[list[dict], list[GapComplex]]:
    if not done:
        return [], list(complexes)
    pending = _pending_after(complexes, done)
    if pending is None:
        return [], list(complexes)
    return list(done), pending


def _lookup_with_backoff(complex_row: GapComplex) -> SoccerComplexHit | None:
    """Look up one complex. A failed call waits, then tries again."""

    attempts = len(_LOOKUP_BACKOFF_SECONDS) + 1
    for attempt in range(attempts):
        try:
            return lookup_soccer_complex(complex_row.name, complex_row.city, complex_row.state)
        except PlacesUnavailable:
            if attempt == attempts - 1:
                raise
            delay = _LOOKUP_BACKOFF_SECONDS[attempt]
            print(
                f"retry\t{_blank(complex_row.name)}\t{_blank(complex_row.city)}\t{_blank(complex_row.state)}\t{delay:.0f}s",
                flush=True,
            )
            time.sleep(delay)
    raise PlacesUnavailable()


def _print_stopped(rows: list[dict], snapshot_path: Path, failed: GapComplex) -> None:
    count = len(rows)
    noun = "complex" if count == 1 else "complexes"
    print(
        "Geoapify lookup unavailable for "
        f"{_blank(failed.name)}, {_blank(failed.city)}, {_blank(failed.state)}. "
        "Recorded as skipped. "
        f"Wrote a partial snapshot of {count} {noun}. No pins were written.",
        flush=True,
    )
    print(f"Wrote {snapshot_path.resolve()}", flush=True)
    if rows:
        print(f"The next run continues after {_blank(str(rows[-1].get('name') or ''))}.", flush=True)
    else:
        print("The next run starts at the first complex.", flush=True)
    print(f"Resume with: {RESUME_COMMAND}", flush=True)


def dry_run(session: Session, *, sleep: float, snapshot_path: Path) -> int:
    if not os.environ.get("GEOAPIFY_API_KEY", "").strip():
        print("GEOAPIFY_API_KEY is not set. No lookup was sent. No pins were written.", flush=True)
        return 1
    complexes = collect_unpinned(session)
    session.close()
    rows, pending = _resume(complexes, _load_partial(snapshot_path))
    if rows:
        last = _blank(str(rows[-1].get("name") or ""))
        print(f"resuming after {last} completed={len(rows)} remaining={len(pending)}", flush=True)
    print(f"candidates={len(complexes)}", flush=True)
    print("name\tcity\tstate\tgames\ttop_hit\taddress\tlatitude\tlongitude", flush=True)
    for index, complex_row in enumerate(pending):
        if index:
            time.sleep(max(0.0, sleep))
        try:
            hit = _lookup_with_backoff(complex_row)
        except PlacesUnavailable:
            row = _unavailable_record(complex_row)
            rows.append(row)
            print(_skipped_line(row), flush=True)
            write_snapshot(snapshot_path, rows, complete=False)
            _print_stopped(rows, snapshot_path, complex_row)
            return 1
        row = _record(complex_row, hit)
        rows.append(row)
        print(_skipped_line(row) if row["skipped"] else _line(row), flush=True)
    write_snapshot(snapshot_path, rows, complete=True)
    hits = sum(1 for row in rows if row["latitude"] is not None and not row["skipped"])
    skipped = sum(1 for row in rows if row["skipped"])
    print(f"candidates={len(rows)} hits={hits} skipped={skipped} misses={len(rows) - hits - skipped}", flush=True)
    print("Dry run. No pins written.", flush=True)
    print(f"Wrote {snapshot_path.resolve()}", flush=True)
    return 0


def _coordinate(value: object, low: float, high: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number < low or number > high:
        return None
    return number


def _manual_apply_pin(pin: VenueFieldPoint, complex_row: GapComplex) -> bool:
    """True when this row is the manual pin the complex --apply wrote."""

    return (
        pin.status == "found"
        and pin.provider is None
        and pin.place_id is None
        and pin.formatted_address is None
        and pin.geocode_kind == "manual"
        and pin.pin_rule == PIN_RULE_MANUAL
        and bool((pin.city or "").strip())
        and pin.latitude is not None
        and pin.longitude is not None
        and pin.venue_name == complex_row.name[:160]
        and pin.city == complex_row.city[:80]
        and pin.state == complex_row.state[:2]
    )


def _reverse_with_backoff(latitude: float, longitude: float) -> SoccerComplexHit | None:
    """Place at one saved pin. A failed call waits, then tries again."""

    attempts = len(_LOOKUP_BACKOFF_SECONDS) + 1
    for attempt in range(attempts):
        try:
            return reverse_geocode_place(latitude, longitude)
        except PlacesUnavailable:
            if attempt == attempts - 1:
                raise
            delay = _LOOKUP_BACKOFF_SECONDS[attempt]
            print(f"retry\t{latitude:.6f}\t{longitude:.6f}\t{delay:.0f}s", flush=True)
            time.sleep(delay)
    raise PlacesUnavailable()


def _place_item(complex_row: GapComplex, hit: SoccerComplexHit) -> dict:
    return {
        "name": complex_row.name,
        "city": complex_row.city,
        "state": complex_row.state,
        "top_hit_name": hit.name,
        "formatted_address": hit.formatted_address,
        "hit_state": hit.state,
        "geocode_kind": hit.kind,
    }


def drop_failed_pins(session: Session, *, write: bool, sleep: float = 0.2) -> int:
    """Remove manual pins whose saved coordinate fails the name check.

    Reads pins from the database. Does not read or write a snapshot. The
    place comes from a reverse lookup, not the complex text search. Does not
    change games, scores, or ECNL rows. A place that names the field is kept.
    An out-of-state place is kept. The state check is states_match, unchanged.
    Blank-city pins are left in place.
    """

    if not os.environ.get("GEOAPIFY_API_KEY", "").strip():
        print("GEOAPIFY_API_KEY is not set. No lookup was sent. No pins were removed.", flush=True)
        return 1
    complexes = mls_city_complexes(session)
    blank_names = {group.name.casefold() for group in blank_city_groups(session)}
    before = _game_rows(session)
    removed = 0
    kept = 0
    skipped_blank = 0
    skipped_other = 0
    skipped_state = 0
    skipped_far = 0
    skipped_unavailable = 0
    skipped_no_place = 0
    verb = "remove" if write else "would remove"
    looked_up = 0
    for complex_row in complexes:
        label_place = f"{_blank(complex_row.name)}\t{_blank(complex_row.city)}\t{_blank(complex_row.state)}"
        if complex_row.name.casefold() in blank_names:
            skipped_blank += 1
            print(f"skip\t{label_place}\tblank city", flush=True)
            continue
        pin = session.get(VenueFieldPoint, complex_row.venue_key)
        if pin is None:
            continue
        if not _manual_apply_pin(pin, complex_row):
            skipped_other += 1
            print(f"skip\t{label_place}\tnot the manual pin", flush=True)
            continue
        if looked_up:
            time.sleep(max(0.0, sleep))
        looked_up += 1
        try:
            hit = _reverse_with_backoff(pin.latitude, pin.longitude)
        except PlacesUnavailable:
            skipped_unavailable += 1
            print(f"skip\t{label_place}\tlookup unavailable", flush=True)
            continue
        if hit is None or (not hit.name.strip() and hit.kind != "city"):
            skipped_no_place += 1
            print(f"skip\t{label_place}\tno place", flush=True)
            continue
        if miles_between(pin.latitude, pin.longitude, hit.latitude, hit.longitude) > _PIN_PLACE_MILES:
            skipped_far += 1
            print(f"skip\t{label_place}\tnot at the pin", flush=True)
            continue
        if not states_match(complex_row.state, hit.state):
            skipped_state += 1
            print(f"skip\t{label_place}\t{hit.state}", flush=True)
            continue
        reason = _place_skip_reason(_place_item(complex_row, hit))
        if reason is None:
            kept += 1
            continue
        if write:
            session.delete(pin)
        removed += 1
        print(f"{verb}\t{label_place}\t{reason}", flush=True)
    session.flush()
    if _game_rows(session) != before:
        session.rollback()
        raise SystemExit("Game rows changed. Nothing was removed.")
    if write:
        session.commit()
    else:
        session.rollback()
    count = "removed" if write else "would_remove"
    print(
        f"{count}={removed} kept={kept} skipped_blank={skipped_blank} skipped_other={skipped_other} "
        f"skipped_state={skipped_state} skipped_far={skipped_far} skipped_unavailable={skipped_unavailable} "
        f"skipped_no_place={skipped_no_place}",
        flush=True,
    )
    if not write:
        print("Dry run. No pins removed. Games were not changed.", flush=True)
        print(f"Remove them with: {DROP_COMMAND}", flush=True)
    elif removed:
        print("Pins that fail the name check were removed. Games were not changed.", flush=True)
    else:
        print("No pins removed. Games were not changed.", flush=True)
    if skipped_unavailable:
        print("A place could not be read. That pin was left in place. Run the same command again.", flush=True)
        print(f"Resume with: {DROP_COMMAND}", flush=True)
        return 1
    return 0


def apply_snapshot(session: Session, snapshot_path: Path) -> int:
    """Save reviewed hits as manual pins. Does not call Geoapify and does not change games."""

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
    current = {row.venue_key: row for row in unpinned_mls_complexes(session)}
    saved = 0
    skipped_pinned = 0
    skipped_absent = 0
    skipped_no_point = 0
    skipped_state = 0
    skipped_place = 0
    now = datetime.now(UTC)
    for item in complexes:
        if not isinstance(item, dict):
            skipped_no_point += 1
            continue
        key = str(item.get("venue_key") or "")
        latitude = _coordinate(item.get("latitude"), -90, 90)
        longitude = _coordinate(item.get("longitude"), -180, 180)
        if item.get("skipped") is True or (
            latitude is not None and longitude is not None and not states_match(str(item.get("state") or ""), str(item.get("hit_state") or ""))
        ):
            skipped_state += 1
            continue
        if not key or latitude is None or longitude is None:
            skipped_no_point += 1
            continue
        reason = _place_skip_reason(item)
        if reason is not None:
            skipped_place += 1
            print(
                f"skip\t{_blank(str(item.get('name') or ''))}\t{_blank(str(item.get('city') or ''))}\t{_blank(str(item.get('state') or ''))}\t{reason}",
                flush=True,
            )
            continue
        live = current.get(key)
        if live is None:
            if session.get(VenueFieldPoint, key) is not None:
                skipped_pinned += 1
            else:
                skipped_absent += 1
            continue
        if session.get(VenueFieldPoint, key) is not None:
            skipped_pinned += 1
            continue
        session.add(
            VenueFieldPoint(
                venue_key=live.venue_key,
                venue_name=live.name[:160],
                city=live.city[:80],
                state=live.state[:2],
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
        saved += 1
        print(f"save\t{live.name}\t{live.city}\t{live.state}\t{latitude:.6f}\t{longitude:.6f}", flush=True)
    session.flush()
    if _game_rows(session) != before:
        session.rollback()
        raise SystemExit("Game rows changed. Nothing was saved.")
    session.commit()
    print(
        f"saved={saved} skipped_pinned={skipped_pinned} skipped_absent={skipped_absent} skipped_no_point={skipped_no_point} skipped_state={skipped_state} skipped_place={skipped_place}",
        flush=True,
    )
    if saved:
        print("Manual pins saved. Games were not changed.", flush=True)
    else:
        print("No pins written. Games were not changed.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dry-run Geoapify lookups for MLS complexes with a city and no pin.")
    parser.add_argument(
        "--drop-failed",
        action="store_true",
        help=(
            "List saved manual pins whose place fails the name check. "
            "With --apply, remove those pins. Does not read a snapshot. Does not change games."
        ),
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Save kept snapshot hits as manual pins. With --drop-failed, remove pins that fail "
            "the name check instead. A street, trail, town center, or city center is not written. "
            "Saving from a snapshot does not call Geoapify. Removing pins looks up each saved coordinate."
        ),
    )
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args(argv)
    session = SessionLocal()
    try:
        if args.drop_failed:
            return drop_failed_pins(session, write=args.apply, sleep=args.sleep)
        if args.apply:
            return apply_snapshot(session, SNAPSHOT)
        return dry_run(session, sleep=args.sleep, snapshot_path=SNAPSHOT)
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
