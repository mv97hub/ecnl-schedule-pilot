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
sorts first. The club name is not the place.

The city and state are that club's home, taken from other MLS games where
that team is home and the city is filled. The city with the most of those
games wins. A tie uses the name that sorts first. The state is the one those
games use most often for that city, with the same tie break. When that team
has no filled-city MLS home game, or the chosen city has no state, the
complex is skipped and the reason is printed. ECNL games and games where the
club is the away team are not used.

The text query is the cleaned complex name, that city, that state, and the
word soccer. The request is biased to that city in that state. The first
result is the top hit. It is kept only when its state matches that home
state. A full state name and a two-letter code match. A hit with no state, or
a different state, is printed with the hit state and is not a saveable pin.

The snapshot is scripts/snapshots/mls-blank-city-home-team.json. Review it
before saving anything.

    python scripts/dry_run_mls_blank_city_pins.py --apply

--apply reads that snapshot and does not call Geoapify again. A kept hit with
coordinates is saved the same way an admin manual pin is saved: pin_rule
manual, so a later lookup does not replace it. It writes that pin only when
the geocoded place name is that complex in the inferred city. The address has
to name that city. A street, a trail, a town center, or a city center is not
a field, and neither is a different place or a place in another town. Those
hits are not written, even when the snapshot stored coordinates. That is the
same place check the known-city script uses. The state check is unchanged: a
hit with no state, or a different state, stays unpinned. When a written hit
has a city, city and state are written onto the MLS games still in the
blank-city group, and nothing else. State is stored only as two uppercase
letters. A hit state that is not two letters leaves the game state blank. A
hit with no city does not change games. A skipped hit is not written. A
complex that gained a pin after the dry-run is left alone. Venue names, field
names, scores, and ECNL rows stay as they are.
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
    SoccerComplexHit,
    lookup_soccer_complex,
    names_match,
    soccer_complex_query,
    state_code,
    states_match,
)

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-blank-city-home-team.json"
_SECRET_MARKERS = ("apikey", "api_key", "authorization", "password", "geoapify_api_key", "database_url", "bearer")


class _Complex:
    def __init__(
        self,
        name: str,
        home_team: str,
        game_count: int,
        state: str,
        venue_key: str,
        inferred_city: str,
        inferred_state: str,
        skip_reason: str,
    ) -> None:
        self.name = name
        self.home_team = home_team
        self.game_count = game_count
        self.state = state
        self.venue_key = venue_key
        self.inferred_city = inferred_city
        self.inferred_state = inferred_state
        self.skip_reason = skip_reason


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
    return _top_label(counts)


def _top_label(counts: Counter[str]) -> str:
    return sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold(), item[0]))[0][0]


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
    """City played most often as home, that city's usual state, and a skip reason.

    The reason is empty when both a city and a state are known. A blank reason
    is the only case that is sent to Geoapify.
    """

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


def _keep(inferred_state: str, hit: SoccerComplexHit | None) -> bool:
    return hit is not None and bool(inferred_state) and states_match(inferred_state, hit.state)


def _record(complex_row: _Complex, hit: SoccerComplexHit | None) -> dict:
    save = not complex_row.skip_reason and _keep(complex_row.inferred_state, hit)
    return {
        "venue_key": complex_row.venue_key,
        "name": complex_row.name,
        "home_team": complex_row.home_team,
        "inferred_city": complex_row.inferred_city,
        "inferred_state": complex_row.inferred_state,
        "game_count": complex_row.game_count,
        "complex_state": complex_row.state,
        "query": ""
        if complex_row.skip_reason
        else soccer_complex_query(complex_row.name, complex_row.inferred_city, complex_row.inferred_state),
        "top_hit_name": "" if hit is None else hit.name,
        "formatted_address": "" if hit is None else hit.formatted_address,
        "city": _write_city(hit.city) if save and hit is not None else "",
        "state": _write_state(hit.state) if save and hit is not None else "",
        "hit_city": "" if hit is None else hit.city,
        "hit_state": "" if hit is None else hit.state,
        "latitude": None if not save or hit is None else hit.latitude,
        "longitude": None if not save or hit is None else hit.longitude,
        "geocode_kind": None if hit is None else hit.kind,
        "skipped": bool(complex_row.skip_reason) or (hit is not None and not save),
        "skip_reason": complex_row.skip_reason,
    }


def _line(row: dict) -> str:
    latitude = "" if row["latitude"] is None else f"{row['latitude']:.6f}"
    longitude = "" if row["longitude"] is None else f"{row['longitude']:.6f}"
    return "\t".join(
        (
            _blank(row["name"]),
            _blank(row["home_team"]),
            _blank(row["inferred_city"]),
            _blank(row["inferred_state"]),
            str(row["game_count"]),
            _blank(row["top_hit_name"]),
            _blank(row["formatted_address"]),
            _blank(row["hit_city"]),
            _blank(row["hit_state"]),
            latitude,
            longitude,
        )
    )


def _skipped_line(row: dict) -> str:
    parts = [
        "skipped",
        _blank(row["name"]),
        _blank(row["home_team"]),
        _blank(row["inferred_city"]),
        _blank(row["inferred_state"]),
        str(row["game_count"]),
        _blank(row["top_hit_name"]),
        _blank(row["formatted_address"]),
        _blank(row["hit_city"]),
        _blank(row["hit_state"]),
    ]
    reason = _blank(row.get("skip_reason") or "")
    if reason:
        parts.append(reason)
    return "\t".join(parts)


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
            "Dry run. No pins were written. The query is the complex, the home team's "
            "usual city and state, and the word soccer. The club name is not the place. "
            "A skipped hit is a different state, or no state, and is not a saveable pin. "
            "A complex with no filled-city MLS home game is skipped and is not a saveable pin. "
            "--apply saves a kept hit as a manual pin only when the geocoded place name is "
            "that complex in the inferred city. A street, a trail, a town center, or a city "
            "center is not written, and neither is a different place or another town, even "
            "when the snapshot stored coordinates. When a written hit has a city, --apply "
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
    places = _home_places(session)
    session.rollback()
    rows: list[_Complex] = []
    for group in groups:
        home = _home_team(group.game_ids, names)
        if not home:
            inferred_city, inferred_state, reason = "", "", "no home team on the MLS games at this complex"
        else:
            inferred_city, inferred_state, reason = _infer_home(places.get(home))
        rows.append(
            _Complex(
                name=group.name,
                home_team=home,
                game_count=group.game_count,
                state=group.state,
                venue_key=make_venue_key(group.name, "", _write_state(group.state)),
                inferred_city=inferred_city,
                inferred_state=inferred_state,
                skip_reason=reason,
            )
        )
    return rows


def dry_run(session: Session, *, sleep: float, snapshot_path: Path) -> int:
    if not os.environ.get("GEOAPIFY_API_KEY", "").strip():
        print("GEOAPIFY_API_KEY is not set. No lookup was sent. No pins were written.", flush=True)
        return 1
    complexes = collect_blank(session)
    session.close()
    print(f"candidates={len(complexes)}", flush=True)
    print(
        "name\thome_team\tinferred_city\tinferred_state\tgames\ttop_hit\taddress\thit_city\thit_state\tlatitude\tlongitude",
        flush=True,
    )
    rows: list[dict] = []
    looked_up = False
    for complex_row in complexes:
        if complex_row.skip_reason:
            row = _record(complex_row, None)
            rows.append(row)
            print(_skipped_line(row), flush=True)
            continue
        if looked_up:
            time.sleep(max(0.0, sleep))
        looked_up = True
        try:
            hit = lookup_soccer_complex(complex_row.name, complex_row.inferred_city, complex_row.inferred_state)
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


# A trailing word that means the geocoded place is a road or a trail, not a field.
# Same lists as the known-city script.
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

    The place name has to be this complex, and the address has to name the
    inferred home city. A street, a trail, a town center, or a city center
    is not a field. The state check is separate and is not changed here.
    """

    place = str(item.get("top_hit_name") or "")
    city = str(item.get("inferred_city") or "")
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


def _state_blocked(item: dict, latitude: float | None, longitude: float | None) -> bool:
    if item.get("skipped") is True:
        return True
    if latitude is None or longitude is None:
        return False
    inferred = str(item.get("inferred_state") or "")
    if not inferred.strip():
        return True
    return not states_match(inferred, str(item.get("hit_state") or ""))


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
    skipped_place = 0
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
        reason = _place_skip_reason(item)
        if reason is not None:
            skipped_place += 1
            print(
                f"skip\t{_blank(str(item.get('name') or ''))}\t{_blank(str(item.get('inferred_city') or ''))}\t{_blank(str(item.get('inferred_state') or ''))}\t{reason}",
                flush=True,
            )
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
        f"skipped_no_point={skipped_no_point} skipped_state={skipped_state} skipped_place={skipped_place}",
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
        help=(
            "Save kept snapshot hits as manual pins. Skipped hits are not written. "
            "A street, trail, town center, or city center is not written, and neither is "
            "a place that is not this complex in the inferred city. Does not call Geoapify."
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
