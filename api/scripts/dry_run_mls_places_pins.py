#!/usr/bin/env python3
"""Look up every MLS Next complex, including blank-city groups and existing pins.

Do not run this from the schedule cron. The dry run reads the database and
calls the Google Places API (New) with GOOGLE_MAPS_API_KEY. It does not write
pins, and it does not change a game city, venue name, field name, or score.
The key is read from that variable only. It is not printed, it is not written
into the snapshot, and it is not read from a NEXT_PUBLIC_ or EXPO_PUBLIC_ name.

From the api directory:

    python scripts/dry_run_mls_places_pins.py

Each selected complex is one MLS place. Field numbers are stripped. TBD is
skipped. A complex with a city is searched in that city and state. A blank-city
group is searched in the home team's usual city. The home team is the one on
the most MLS games at that complex. That team's filled-city MLS home games
supply the city, and the state those games use for that city. When the blank
group already shares a state, the hit must match that state. A venue_field_point
row does not skip the complex. An existing pin is not trusted. A blank group
with no home city is listed and is not sent to Places.

The text query is the complex name, that city, that state, and the word soccer.
The request is biased to that city. The first place is the top hit. It is kept
only when its state matches, the place name is that complex, and the address
names that city. A full state name and a two-letter code match. A hit with no
state, or a different state, is not a saveable pin. That state check is
states_match. A street, a trail, a town center, or a city center is not a field.

The snapshot is scripts/snapshots/mls-places-complex-pins.json. Review it
before saving anything. A failed lookup is retried three times, waiting 1
second, then 2, then 4. If Places is still unavailable, that complex is
recorded as left in place and is not a saveable pin. Every complex through
that skip is written with complete set to false. Run the same command again
with no extra flags. That run continues after the skipped complex and does
not look it up again. Delete the partial snapshot to start over.

    python scripts/dry_run_mls_places_pins.py --apply

--apply reads a finished snapshot. It does not call Places again. It saves a
pin only when the result names that complex in that city and the state
matches. An existing pin is replaced in that case. When the result does not
name that complex, including a street, a trail, a town center, a city
center, another town, a different state, or a miss, the stored coordinates
are cleared and the row is kept as a miss. The field map then does not look
that complex up again. An existing pin is not kept just because the row is
already there. A lookup that was unavailable, and a blank group that was not
sent to Places, are left unchanged. A partial snapshot is not applied.
A blank-city pin is stored on the blank-city key. Game city and state are
not written. Games, scores, and ECNL rows are not changed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.field_gaps import MLS_SOURCE, blank_city_groups, mls_city_complexes
from app.google_places import (
    PlacesUnavailable,
    clear_city_cache,
    lookup_mls_complex,
    maps_api_key,
    place_skip_reason,
)
from app.locations import _display_city, _display_state, make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import PIN_RULE_MANUAL, PIN_RULE_MISS, SoccerComplexHit, soccer_complex_query, states_match

_LEAVE_REASONS = frozenset(
    {
        "lookup unavailable",
        "no home team on the MLS games at this complex",
        "no filled-city MLS home game for this team",
        "no state on the filled-city MLS home games for this team",
    }
)

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-places-complex-pins.json"
RESUME_COMMAND = "python scripts/dry_run_mls_places_pins.py"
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
_COMPLETE_NOTE = (
    "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
    "A skipped hit is a different state, or no state, and is not a saveable pin. "
    "A hit whose place is a street, trail, town center, or city center, or whose "
    "place name is not this complex in this city, is not a saveable pin. "
    "An existing pin is not kept unless this result names that complex. "
    "Blank-city groups are searched in the home team's usual city. "
    "A blank group with no home city is not sent to Places. "
    "A skipped lookup was unavailable after retries. That pin is left in place. "
    "--apply replaces a pin only when the result names that complex. When it does not, "
    "the coordinates are cleared and the row is kept as a miss. Game city and state "
    "are not written. It does not call Places again."
)


@dataclass(frozen=True)
class FieldTarget:
    """One MLS complex. ``city`` and ``state`` are what the name check uses.

    ``stored_city`` and ``stored_state`` are written on the pin. For a
    blank-city group those stay blank so the game city is not copied onto
    the pin. ``pre_skip`` is set when the group cannot be sent to Places.
    """

    venue_key: str
    name: str
    city: str
    state: str
    game_count: int
    stored_city: str
    stored_state: str
    blank_city: bool
    pre_skip: str
    home_team: str


def _top_label(counts: Counter[str]) -> str:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[0][0]


def _home_names(session: Session) -> dict[int, str]:
    rows = session.execute(
        select(ScheduleGame.id, ScheduleTeam.name)
        .join(ScheduleTeam, ScheduleTeam.id == ScheduleGame.home_team_id)
        .where(ScheduleGame.source == MLS_SOURCE)
    ).all()
    return {int(game_id): _blank(name or "") for game_id, name in rows}


def _home_team(game_ids: tuple[int, ...], names: dict[int, str]) -> str:
    counts: Counter[str] = Counter()
    for game_id in game_ids:
        label = names.get(game_id, "")
        if label:
            counts[label] += 1
    if not counts:
        return ""
    return _top_label(counts)


def _home_places(session: Session) -> dict[str, Counter[tuple[str, str]]]:
    """Filled city and state on MLS games where the club is the home team."""

    rows = session.execute(
        select(ScheduleTeam.name, ScheduleGame.city, ScheduleGame.state)
        .join(ScheduleTeam, ScheduleTeam.id == ScheduleGame.home_team_id)
        .where(ScheduleGame.source == MLS_SOURCE)
    ).all()
    places: dict[str, Counter[tuple[str, str]]] = {}
    for name, city, state in rows:
        label = _blank(name or "")
        display_city = _display_city(city or "")
        if not label or not display_city:
            continue
        places.setdefault(label, Counter())[(display_city, _display_state(state or ""))] += 1
    return places


def _infer_home(places: Counter[tuple[str, str]] | None) -> tuple[str, str, str]:
    """City played most often as home, that city's usual state, and a skip reason."""

    if not places:
        return "", "", "no filled-city MLS home game for this team"
    by_city: Counter[str] = Counter()
    for (city, _state), count in places.items():
        by_city[city] += count
    city = _top_label(by_city)
    by_state: Counter[str] = Counter()
    for (row_city, state), count in places.items():
        if row_city == city and state:
            by_state[state] += count
    if not by_state:
        return city, "", "no state on the filled-city MLS home games for this team"
    return city, _top_label(by_state), ""


def _stored_state(value: str) -> str:
    state = _display_state(value or "")
    if len(state) == 2 and state.isalpha():
        return state
    return ""


def _blank_targets(session: Session) -> list[FieldTarget]:
    """Blank-city MLS groups. The search city is the home team's usual city."""

    names = _home_names(session)
    places = _home_places(session)
    rows: list[FieldTarget] = []
    for group in blank_city_groups(session):
        home = _home_team(group.game_ids, names)
        if not home:
            inferred_city, inferred_state, reason = "", "", "no home team on the MLS games at this complex"
        else:
            inferred_city, inferred_state, reason = _infer_home(places.get(home))
        group_state = _display_state(group.state or "")
        check_state = group_state or inferred_state
        pre_skip = ""
        if not inferred_city:
            pre_skip = reason or "no filled-city MLS home game for this team"
        elif not check_state:
            pre_skip = reason or "no state on the filled-city MLS home games for this team"
        stored_state = _stored_state(group_state)
        rows.append(
            FieldTarget(
                venue_key=make_venue_key(group.name, "", stored_state),
                name=group.name,
                city=inferred_city,
                state=check_state,
                game_count=group.game_count,
                stored_city="",
                stored_state=stored_state,
                blank_city=True,
                pre_skip=pre_skip,
                home_team=home,
            )
        )
    return rows


def load_targets(session: Session) -> list[FieldTarget]:
    """Every MLS complex except TBD. Blank-city groups are included."""

    known = [
        FieldTarget(
            venue_key=row.venue_key,
            name=row.name,
            city=row.city,
            state=row.state,
            game_count=row.game_count,
            stored_city=row.city,
            stored_state=row.state[:2],
            blank_city=False,
            pre_skip="",
            home_team="",
        )
        for row in mls_city_complexes(session)
    ]
    rows = known + _blank_targets(session)
    rows.sort(key=lambda row: (row.name.casefold(), row.state, row.city.casefold(), row.venue_key))
    return rows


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


def _action(row: dict, had_pin: bool) -> str:
    if row.get("skip_reason") == "lookup unavailable":
        return "leave"
    keep = row["latitude"] is not None and row["longitude"] is not None and not row["skipped"]
    if keep:
        return "replace" if had_pin else "save"
    if had_pin:
        return "remove"
    if row["skipped"]:
        return "skip"
    return "miss"


def _record(complex_row: FieldTarget, hit: SoccerComplexHit | None, existing: tuple[float | None, float | None] | None) -> dict:
    state_ok = hit is not None and states_match(complex_row.state, hit.state)
    row = {
        "venue_key": complex_row.venue_key,
        "name": complex_row.name,
        "city": complex_row.city,
        "state": complex_row.state,
        "game_count": complex_row.game_count,
        "blank_city": complex_row.blank_city,
        "home_team": complex_row.home_team,
        "stored_city": complex_row.stored_city,
        "stored_state": complex_row.stored_state,
        "query": soccer_complex_query(complex_row.name, complex_row.city, complex_row.state),
        "top_hit_name": "" if hit is None else hit.name,
        "formatted_address": "" if hit is None else hit.formatted_address,
        "hit_state": "" if hit is None else hit.state,
        "latitude": None if hit is None else hit.latitude,
        "longitude": None if hit is None else hit.longitude,
        "geocode_kind": None if hit is None else hit.kind,
        "skipped": False,
        "had_pin": existing is not None,
        "existing_latitude": None if existing is None else existing[0],
        "existing_longitude": None if existing is None else existing[1],
    }
    reason = place_skip_reason(row) if state_ok else None
    save = state_ok and reason is None
    if not save:
        row["latitude"] = None
        row["longitude"] = None
    row["skipped"] = hit is not None and not save
    if reason:
        row["skip_reason"] = reason
    elif hit is not None and not state_ok:
        row["skip_reason"] = "different state" if _blank(hit.state) else "no state"
    row["action"] = _action(row, existing is not None)
    return row


def _pre_skip_record(complex_row: FieldTarget, existing: tuple[float | None, float | None] | None) -> dict:
    """A blank-city group that cannot be searched. An existing pin stays."""

    row = _record(complex_row, None, existing)
    row["query"] = ""
    row["skipped"] = True
    row["skip_reason"] = complex_row.pre_skip
    row["latitude"] = None
    row["longitude"] = None
    row["action"] = "leave" if existing is not None else "skip"
    return row


def _unavailable_record(complex_row: FieldTarget, existing: tuple[float | None, float | None] | None) -> dict:
    """A lookup that stayed down. The existing pin is left in place."""

    row = _record(complex_row, None, existing)
    row["skipped"] = True
    row["skip_reason"] = "lookup unavailable"
    row["latitude"] = None
    row["longitude"] = None
    row["action"] = "leave"
    return row


def _line(row: dict) -> str:
    latitude = "" if row["latitude"] is None else f"{row['latitude']:.6f}"
    longitude = "" if row["longitude"] is None else f"{row['longitude']:.6f}"
    return "\t".join(
        (
            str(row["action"]),
            _blank(row["name"]),
            _blank(row["city"]),
            _blank(row["state"]),
            str(row["game_count"]),
            _blank(row["top_hit_name"]),
            _blank(row["formatted_address"]),
            _blank(row["hit_state"]),
            latitude,
            longitude,
            _blank(str(row.get("skip_reason") or "")),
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
        "Partial dry run. Places stopped before the list finished. "
        "No pins were written. Games, scores, and ECNL rows were not changed. "
        f"{where} Resume with: {RESUME_COMMAND}"
    )


def _counts(rows: list[dict]) -> dict[str, int]:
    hits = sum(1 for row in rows if row["action"] in {"save", "replace"})
    skipped = sum(1 for row in rows if row["skipped"])
    misses = sum(1 for row in rows if row["action"] == "miss")
    replace = sum(1 for row in rows if row["action"] == "replace")
    remove = sum(1 for row in rows if row["action"] == "remove")
    return {
        "candidates": len(rows),
        "hits": hits,
        "skipped": skipped,
        "misses": misses,
        "replace": replace,
        "remove": remove,
    }


def _payload(rows: list[dict], *, complete: bool) -> dict:
    return {
        "captured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "complete": complete,
        "dry_run": True,
        "provider": "google-places",
        "note": _note(rows, complete=complete),
        "counts": _counts(rows),
        "complexes": rows,
    }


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


def write_snapshot(path: Path, rows: list[dict], *, complete: bool = True) -> None:
    payload = _payload(rows, complete=complete)
    text = json.dumps(payload, indent=2) + "\n"
    _reject_secrets(payload, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def collect_complexes(session: Session) -> tuple[list[FieldTarget], dict[str, tuple[float | None, float | None]]]:
    """Read every MLS complex, including blank-city groups, and any stored pin.

    A pin row does not remove the complex from the list. The transaction is
    rolled back. Nothing is written.
    """

    _read_only(session)
    rows = load_targets(session)
    pins: dict[str, tuple[float | None, float | None]] = {}
    keys = [row.venue_key for row in rows]
    if keys:
        stored = session.scalars(select(VenueFieldPoint).where(VenueFieldPoint.venue_key.in_(keys))).all()
        for pin in stored:
            pins[pin.venue_key] = (pin.latitude, pin.longitude)
    session.rollback()
    return rows, pins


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


def _pending_after(complexes: list[FieldTarget], done: list[dict]) -> list[FieldTarget] | None:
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


def _resume(complexes: list[FieldTarget], done: list[dict] | None) -> tuple[list[dict], list[FieldTarget]]:
    if not done:
        return [], list(complexes)
    pending = _pending_after(complexes, done)
    if pending is None:
        return [], list(complexes)
    return list(done), pending


def _lookup_with_backoff(complex_row: FieldTarget) -> SoccerComplexHit | None:
    """Look up one complex. A failed call waits, then tries again."""

    attempts = len(_LOOKUP_BACKOFF_SECONDS) + 1
    for attempt in range(attempts):
        try:
            return lookup_mls_complex(complex_row.name, complex_row.city, complex_row.state)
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


def _print_stopped(rows: list[dict], snapshot_path: Path, failed: FieldTarget) -> None:
    count = len(rows)
    noun = "complex" if count == 1 else "complexes"
    print(
        "Places lookup unavailable for "
        f"{_blank(failed.name)}, {_blank(failed.city)}, {_blank(failed.state)}. "
        "Recorded as left in place. "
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
    if not maps_api_key():
        print("GOOGLE_MAPS_API_KEY is not set. No lookup was sent. No pins were written.", flush=True)
        return 1
    clear_city_cache()
    complexes, pins = collect_complexes(session)
    session.close()
    rows, pending = _resume(complexes, _load_partial(snapshot_path))
    if rows:
        last = _blank(str(rows[-1].get("name") or ""))
        print(f"resuming after {last} completed={len(rows)} remaining={len(pending)}", flush=True)
    print(f"candidates={len(complexes)}", flush=True)
    print(
        "action\tname\tcity\tstate\tgames\ttop_hit\taddress\thit_state\tlatitude\tlongitude\treason",
        flush=True,
    )
    looked_up = False
    for complex_row in pending:
        existing = pins.get(complex_row.venue_key)
        if complex_row.pre_skip:
            row = _pre_skip_record(complex_row, existing)
            rows.append(row)
            print(_line(row), flush=True)
            continue
        if looked_up:
            time.sleep(max(0.0, sleep))
        looked_up = True
        try:
            hit = _lookup_with_backoff(complex_row)
        except PlacesUnavailable:
            row = _unavailable_record(complex_row, existing)
            rows.append(row)
            print(_line(row), flush=True)
            write_snapshot(snapshot_path, rows, complete=False)
            _print_stopped(rows, snapshot_path, complex_row)
            return 1
        row = _record(complex_row, hit, existing)
        rows.append(row)
        print(_line(row), flush=True)
    write_snapshot(snapshot_path, rows, complete=True)
    counts = _counts(rows)
    print(
        f"candidates={counts['candidates']} hits={counts['hits']} skipped={counts['skipped']} "
        f"misses={counts['misses']} replace={counts['replace']} remove={counts['remove']}",
        flush=True,
    )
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


def _keepable(item: dict) -> bool:
    """True when this result names that complex in that city and the state matches."""

    if str(item.get("skip_reason") or "") in _LEAVE_REASONS or item.get("skipped") is True:
        return False
    latitude = _coordinate(item.get("latitude"), -90, 90)
    longitude = _coordinate(item.get("longitude"), -180, 180)
    if latitude is None or longitude is None:
        return False
    if not states_match(str(item.get("state") or ""), str(item.get("hit_state") or "")):
        return False
    return place_skip_reason(item) is None


def _remove_reason(item: dict) -> str:
    hit_state = _blank(str(item.get("hit_state") or ""))
    hit_name = _blank(str(item.get("top_hit_name") or ""))
    if not states_match(str(item.get("state") or ""), str(item.get("hit_state") or "")):
        if hit_state:
            return "different state"
        if hit_name or item.get("skipped") is True:
            return "no state"
        return "miss"
    reason = place_skip_reason(item)
    if reason:
        return reason
    return "miss"


def _write_pin(session: Session, live: FieldTarget, latitude: float, longitude: float, now: datetime) -> str:
    pin = session.get(VenueFieldPoint, live.venue_key)
    action = "replace" if pin is not None else "save"
    city = live.stored_city[:80]
    state = live.stored_state[:2]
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
    """Replace a pin only when the result names that complex. Does not call Places.

    A pin whose result does not name the complex has its coordinates cleared
    and is kept as a miss. A lookup that was unavailable, and a blank group
    that was not sent to Places, are left as stored. Games are not changed.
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
    current = {row.venue_key: row for row in load_targets(session)}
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
            print(f"leave\t{live.name}\t{live.city}\t{live.state}", flush=True)
            continue
        if _keepable(item):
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
            print(f"{action}\t{live.name}\t{live.city}\t{live.state}\t{latitude:.6f}\t{longitude:.6f}", flush=True)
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
        print(f"remove\t{live.name}\t{live.city}\t{live.state}\t{_remove_reason(item)}", flush=True)
    session.flush()
    if _game_rows(session) != before:
        session.rollback()
        raise SystemExit("Game rows changed. Nothing was saved.")
    session.commit()
    print(
        f"saved={saved} replaced={replaced} removed={removed} left={left} skipped_absent={skipped_absent}",
        flush=True,
    )
    if saved or replaced or removed:
        print("Pins updated from the reviewed Places results. Games were not changed.", flush=True)
    else:
        print("No pins written. Games were not changed.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dry-run Google Places lookups for every MLS complex, including blank-city groups.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help=(
            "Replace a pin when the finished snapshot names that complex. "
            "Clear a pin when it does not. Leave a lookup that was unavailable "
            "and a blank group that was not sent to Places. "
            "Does not call Places. Does not change games."
        ),
    )
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args(argv)
    session = SessionLocal()
    try:
        if args.apply:
            return apply_snapshot(session, SNAPSHOT)
        return dry_run(session, sleep=args.sleep, snapshot_path=SNAPSHOT)
    finally:
        session.close()


if __name__ == "__main__":
    raise SystemExit(main())
