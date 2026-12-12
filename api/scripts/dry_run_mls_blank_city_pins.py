#!/usr/bin/env python3
"""Look up MLS complexes that have no city. Dry-run unless --apply.

Do not run this from the schedule cron. The dry-run reads the database and
calls Geoapify with GEOAPIFY_API_KEY. It does not write pins or game cities.
The key is not printed and is not written into the snapshot.

From the api directory:

    python scripts/dry_run_mls_blank_city_pins.py

The list is the admin blank-city grouping: one row per cleaned complex, MLS
only, TBD left out. Field numbers fold with the existing split. The home team
is the one on the most MLS games at that complex. A tie uses the name that
sorts first. The text query is that complex, that home team, and the word
soccer. It does not include a city.

When the games share a state, the request is biased to that state and a hit
is kept only when its state matches. A full state name and a two-letter code
match. A hit with no state, or a different state, is printed as skipped and
is not a saveable pin. When the games have no shared state, there is nothing
to match, so the search stays the name, the home team, and soccer.

The snapshot is scripts/snapshots/mls-blank-city-home-team.json. Review it
before saving anything.

    python scripts/dry_run_mls_blank_city_pins.py --apply

--apply reads that snapshot and does not call Geoapify again. A kept hit with
coordinates is saved the same way an admin manual pin is saved: pin_rule
manual, so a later lookup does not replace it. When that hit has a city, city
and state are written onto the MLS games still in the blank-city group, and
nothing else. State is stored only as two uppercase letters. A hit state that
is not two letters leaves the game state blank. A hit with no city does not
change games. A skipped hit is not written. A complex that gained a pin after
the dry-run is left alone. Venue names, field names, scores, and ECNL rows
stay as they are.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.field_gaps import CITY_LIMIT, MLS_SOURCE, blank_city_groups
from app.locations import _display_city, _display_state, make_venue_key
from app.models import ScheduleGame, ScheduleTeam, VenueFieldPoint
from app.places import (
    PIN_RULE_MANUAL,
    PlacesUnavailable,
    SoccerHomeTeamHit,
    lookup_soccer_home_team,
    soccer_home_team_query,
    states_match,
)

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-blank-city-home-team.json"
_SECRET_MARKERS = ("apikey", "api_key", "authorization", "password", "geoapify_api_key", "database_url", "bearer")


class _Complex:
    def __init__(self, name: str, home_team: str, game_count: int, state: str, venue_key: str) -> None:
        self.name = name
        self.home_team = home_team
        self.game_count = game_count
        self.state = state
        self.venue_key = venue_key

    @property
    def state_check(self) -> bool:
        return bool(self.state)


def _game_rows(session: Session) -> list[tuple]:
    return list(
        session.execute(
            select(
                ScheduleGame.id,
                ScheduleGame.venue_name,
                ScheduleGame.field_name,
                ScheduleGame.home_score,
                ScheduleGame.away_score,
                ScheduleGame.home_penalty_score,
                ScheduleGame.away_penalty_score,
                ScheduleGame.source,
                ScheduleGame.venue_address,
                ScheduleGame.venue_lat,
                ScheduleGame.venue_lng,
                ScheduleGame.field_surface,
                ScheduleGame.status,
                ScheduleGame.city,
                ScheduleGame.state,
            ).order_by(ScheduleGame.id)
        ).all()
    )


def _same_games(before: list[tuple], after: list[tuple], allowed: set[int]) -> bool:
    """City and state may change only on the MLS games that received a hit city."""

    if len(before) != len(after):
        return False
    for old, new in zip(before, after):
        if tuple(old[:13]) != tuple(new[:13]):
            return False
        if int(old[0]) not in allowed or old[7] != MLS_SOURCE:
            if (old[13], old[14]) != (new[13], new[14]):
                return False
    return True


def _read_only(session: Session) -> None:
    bind = session.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        session.connection().exec_driver_sql("SET TRANSACTION READ ONLY")


def _blank(value: str) -> str:
    return " ".join((value or "").replace("\t", " ").replace("\n", " ").split())


def _write_city(value: object) -> str:
    if not isinstance(value, str):
        return ""
    city = _display_city(value)
    if not city or len(city) > CITY_LIMIT:
        return ""
    return city


def _write_state(value: object) -> str:
    """Uppercase two-letter code. Anything else is stored blank."""

    if not isinstance(value, str):
        return ""
    state = _display_state(value)
    if len(state) == 2 and state.isalpha():
        return state
    return ""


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
    return sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[0][0]


def _keep(complex_state: str, check_state: bool, hit: SoccerHomeTeamHit | None) -> bool:
    if hit is None:
        return False
    if check_state and not states_match(complex_state, hit.state):
        return False
    return True


def _record(complex_row: _Complex, hit: SoccerHomeTeamHit | None) -> dict:
    save = _keep(complex_row.state, complex_row.state_check, hit)
    return {
        "venue_key": complex_row.venue_key,
        "name": complex_row.name,
        "home_team": complex_row.home_team,
        "game_count": complex_row.game_count,
        "complex_state": complex_row.state,
        "state_check": complex_row.state_check,
        "query": soccer_home_team_query(complex_row.name, complex_row.home_team),
        "top_hit_name": "" if hit is None else hit.name,
        "formatted_address": "" if hit is None else hit.formatted_address,
        "city": _write_city(hit.city) if save and hit is not None else "",
        "state": _write_state(hit.state) if save and hit is not None else "",
        "hit_state": "" if hit is None else hit.state,
        "latitude": None if not save or hit is None else hit.latitude,
        "longitude": None if not save or hit is None else hit.longitude,
        "geocode_kind": None if hit is None else hit.kind,
        "skipped": hit is not None and not save,
    }


def _line(row: dict) -> str:
    latitude = "" if row["latitude"] is None else f"{row['latitude']:.6f}"
    longitude = "" if row["longitude"] is None else f"{row['longitude']:.6f}"
    return "\t".join(
        (
            _blank(row["name"]),
            _blank(row["home_team"]),
            str(row["game_count"]),
            _blank(row["top_hit_name"]),
            _blank(row["formatted_address"]),
            _blank(row["city"]),
            _blank(row["state"]),
            latitude,
            longitude,
        )
    )


def _skipped_line(row: dict) -> str:
    return "\t".join(
        (
            "skipped",
            _blank(row["name"]),
            _blank(row["home_team"]),
            str(row["game_count"]),
            _blank(row["top_hit_name"]),
            _blank(row["formatted_address"]),
            _blank(row["hit_state"]),
        )
    )


def _counts(rows: list[dict]) -> dict[str, int]:
    hits = sum(1 for row in rows if row["latitude"] is not None and row["longitude"] is not None and not row["skipped"])
    skipped = sum(1 for row in rows if row["skipped"])
    return {"candidates": len(rows), "hits": hits, "skipped": skipped, "misses": len(rows) - hits - skipped}


def _payload(rows: list[dict]) -> dict:
    return {
        "captured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "complete": True,
        "dry_run": True,
        "provider": "geoapify",
        "note": (
            "Dry run. No pins were written. A skipped hit is not a saveable pin. "
            "--apply saves a kept hit as a manual pin and, when that hit has a city, "
            "writes city and state on the MLS games still in that blank-city group. "
            "It does not call Geoapify again."
        ),
        "counts": _counts(rows),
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


def write_snapshot(path: Path, rows: list[dict]) -> None:
    payload = _payload(rows)
    text = json.dumps(payload, indent=2) + "\n"
    _reject_secrets(payload, text)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def collect_blank(session: Session) -> list[_Complex]:
    """Read the blank-city list and leave the transaction unchanged."""

    _read_only(session)
    groups = blank_city_groups(session)
    names = _home_names(session)
    session.rollback()
    return [
        _Complex(
            name=group.name,
            home_team=_home_team(group.game_ids, names),
            game_count=group.game_count,
            state=group.state,
            venue_key=make_venue_key(group.name, "", _write_state(group.state)),
        )
        for group in groups
    ]


def dry_run(session: Session, *, sleep: float, snapshot_path: Path) -> int:
    if not os.environ.get("GEOAPIFY_API_KEY", "").strip():
        print("GEOAPIFY_API_KEY is not set. No lookup was sent. No pins were written.", flush=True)
        return 1
    complexes = collect_blank(session)
    session.close()
    print(f"candidates={len(complexes)}", flush=True)
    print("name\thome_team\tgames\ttop_hit\taddress\tcity\tstate\tlatitude\tlongitude", flush=True)
    rows: list[dict] = []
    for index, complex_row in enumerate(complexes):
        if index:
            time.sleep(max(0.0, sleep))
        try:
            hit = lookup_soccer_home_team(
                complex_row.name,
                complex_row.home_team,
                complex_row.state if complex_row.state_check else "",
            )
        except PlacesUnavailable:
            print("Geoapify lookup unavailable. No snapshot was written. No pins were written.", flush=True)
            return 1
        row = _record(complex_row, hit)
        rows.append(row)
        print(_skipped_line(row) if row["skipped"] else _line(row), flush=True)
    write_snapshot(snapshot_path, rows)
    counts = _counts(rows)
    print(
        f"candidates={counts['candidates']} hits={counts['hits']} skipped={counts['skipped']} misses={counts['misses']}",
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


def _state_blocked(item: dict, latitude: float | None, longitude: float | None) -> bool:
    if item.get("skipped") is True:
        return True
    if latitude is None or longitude is None:
        return False
    complex_state = str(item.get("complex_state") or "")
    if item.get("state_check") is True or bool(complex_state.strip()):
        return not states_match(complex_state, str(item.get("hit_state") or ""))
    return False


def apply_snapshot(session: Session, snapshot_path: Path) -> int:
    """Save reviewed hits as manual pins. Does not call Geoapify."""

    if not snapshot_path.is_file():
        raise SystemExit(f"No snapshot at {snapshot_path}. Run the dry-run first. Nothing was written.")
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("complete") is not True:
        raise SystemExit("Snapshot is incomplete. Run the dry-run again. Nothing was written.")
    complexes = payload.get("complexes")
    if not isinstance(complexes, list):
        raise SystemExit("Snapshot has no complex list. Nothing was written.")

    before = _game_rows(session)
    groups = {group.name.casefold(): group for group in blank_city_groups(session)}
    saved = 0
    cities = 0
    skipped_pinned = 0
    skipped_absent = 0
    skipped_no_point = 0
    skipped_state = 0
    allowed: set[int] = set()
    now = datetime.now(UTC)
    for item in complexes:
        if not isinstance(item, dict):
            skipped_no_point += 1
            continue
        latitude = _coordinate(item.get("latitude"), -90, 90)
        longitude = _coordinate(item.get("longitude"), -180, 180)
        if _state_blocked(item, latitude, longitude):
            skipped_state += 1
            continue
        if latitude is None or longitude is None:
            skipped_no_point += 1
            continue
        name = str(item.get("name") or "")
        group = groups.get(name.casefold())
        identity = str(item.get("venue_key") or "")
        if group is None:
            if identity and session.get(VenueFieldPoint, identity) is not None:
                skipped_pinned += 1
            else:
                skipped_absent += 1
            continue
        live_blank = make_venue_key(group.name, "", _write_state(group.state))
        identity_pin = identity and session.get(VenueFieldPoint, identity) is not None
        if identity_pin or session.get(VenueFieldPoint, live_blank) is not None:
            skipped_pinned += 1
            continue
        write_city = _write_city(item.get("city"))
        write_state = _write_state(item.get("state"))
        if write_city:
            pin_city, pin_state = write_city, write_state
        else:
            pin_city, pin_state = "", _write_state(group.state)
        dest_key = make_venue_key(group.name, pin_city, pin_state)
        if dest_key not in {live_blank, identity} and session.get(VenueFieldPoint, dest_key) is not None:
            skipped_pinned += 1
            continue
        session.add(
            VenueFieldPoint(
                venue_key=dest_key,
                venue_name=group.name[:160],
                city=pin_city[:80],
                state=pin_state[:2],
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
        if write_city and group.game_ids:
            session.execute(
                update(ScheduleGame)
                .where(ScheduleGame.id.in_(group.game_ids), ScheduleGame.source == MLS_SOURCE)
                .values(city=write_city, state=write_state)
            )
            allowed.update(group.game_ids)
            cities += 1
        saved += 1
        print(f"save\t{group.name}\t{pin_city}\t{pin_state}\t{latitude:.6f}\t{longitude:.6f}", flush=True)
    session.flush()
    if not _same_games(before, _game_rows(session), allowed):
        session.rollback()
        raise SystemExit("Game rows changed outside city and state. Nothing was saved.")
    session.commit()
    print(
        f"saved={saved} cities={cities} skipped_pinned={skipped_pinned} skipped_absent={skipped_absent} "
        f"skipped_no_point={skipped_no_point} skipped_state={skipped_state}",
        flush=True,
    )
    if saved:
        print("Manual pins saved.", flush=True)
    else:
        print("No pins written.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dry-run Geoapify lookups for MLS complexes with a blank city.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Save kept snapshot hits as manual pins. Skipped hits are not written. Does not call Geoapify.",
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
