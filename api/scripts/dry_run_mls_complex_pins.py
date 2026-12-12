#!/usr/bin/env python3
"""Look up MLS complexes that have a city and no pin. Dry-run unless --apply.

Do not run this from the schedule cron. The dry-run reads the database and
calls Geoapify with GEOAPIFY_API_KEY. It does not write pins, and it does not
change a game city, venue name, field name, or score. The key is not printed
and is not written into the snapshot.

From the api directory:

    python scripts/dry_run_mls_complex_pins.py

Each selected complex is one MLS place: field numbers are stripped, TBD is
skipped, and any venue_field_point row is skipped. A miss row is a pin row.
A manual pin is a pin row. The Geoapify query is the complex name, city,
state, and the word soccer. The first result is the top hit.

The snapshot is scripts/snapshots/mls-unpinned-complex-soccer.json. Review it
before saving anything.

    python scripts/dry_run_mls_complex_pins.py --apply

--apply reads that snapshot and saves each hit the same way an admin manual
pin is saved: pin_rule manual, so a later lookup does not replace it. It does
not call Geoapify again. It does not change games, scores, or ECNL rows. A
complex that gained a pin row after the dry-run is left alone.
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
from app.field_gaps import GapComplex, unpinned_mls_complexes
from app.models import ScheduleGame, VenueFieldPoint
from app.places import PIN_RULE_MANUAL, PlacesUnavailable, SoccerComplexHit, lookup_soccer_complex, soccer_complex_query

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-unpinned-complex-soccer.json"
_SECRET_MARKERS = ("apikey", "api_key", "authorization", "password", "geoapify_api_key", "database_url", "bearer")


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


def _record(complex_row: GapComplex, hit: SoccerComplexHit | None) -> dict:
    return {
        "venue_key": complex_row.venue_key,
        "name": complex_row.name,
        "city": complex_row.city,
        "state": complex_row.state,
        "game_count": complex_row.game_count,
        "query": soccer_complex_query(complex_row.name, complex_row.city, complex_row.state),
        "top_hit_name": "" if hit is None else hit.name,
        "formatted_address": "" if hit is None else hit.formatted_address,
        "latitude": None if hit is None else hit.latitude,
        "longitude": None if hit is None else hit.longitude,
        "geocode_kind": None if hit is None else hit.kind,
    }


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


def _payload(rows: list[dict]) -> dict:
    hits = sum(1 for row in rows if row["latitude"] is not None and row["longitude"] is not None)
    return {
        "captured_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "complete": True,
        "dry_run": True,
        "provider": "geoapify",
        "note": (
            "Dry run. No pins were written. Games, scores, and ECNL rows were not changed. "
            "--apply saves a hit as a manual pin and does not call Geoapify again."
        ),
        "counts": {"candidates": len(rows), "hits": hits, "misses": len(rows) - hits},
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


def collect_unpinned(session: Session) -> list[GapComplex]:
    """Read the candidate list and leave the transaction unchanged."""

    _read_only(session)
    rows = unpinned_mls_complexes(session)
    session.rollback()
    return rows


def dry_run(session: Session, *, sleep: float, snapshot_path: Path) -> int:
    if not os.environ.get("GEOAPIFY_API_KEY", "").strip():
        print("GEOAPIFY_API_KEY is not set. No lookup was sent. No pins were written.", flush=True)
        return 1
    complexes = collect_unpinned(session)
    session.close()
    print(f"candidates={len(complexes)}", flush=True)
    print("name\tcity\tstate\tgames\ttop_hit\taddress\tlatitude\tlongitude", flush=True)
    rows: list[dict] = []
    for index, complex_row in enumerate(complexes):
        if index:
            time.sleep(max(0.0, sleep))
        try:
            hit = lookup_soccer_complex(complex_row.name, complex_row.city, complex_row.state)
        except PlacesUnavailable:
            print("Geoapify lookup unavailable. No snapshot was written. No pins were written.", flush=True)
            return 1
        row = _record(complex_row, hit)
        rows.append(row)
        print(_line(row), flush=True)
    write_snapshot(snapshot_path, rows)
    hits = sum(1 for row in rows if row["latitude"] is not None)
    print(f"candidates={len(rows)} hits={hits} misses={len(rows) - hits}", flush=True)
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


def apply_snapshot(session: Session, snapshot_path: Path) -> int:
    """Save reviewed hits as manual pins. Does not call Geoapify and does not change games."""

    if not snapshot_path.is_file():
        raise SystemExit(f"No snapshot at {snapshot_path}. Run the dry-run first. Nothing was written.")
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("complete") is not True:
        raise SystemExit("Snapshot is incomplete. Run the dry-run again. Nothing was written.")
    complexes = payload.get("complexes")
    if not isinstance(complexes, list):
        raise SystemExit("Snapshot has no complex list. Nothing was written.")

    before = _game_rows(session)
    current = {row.venue_key: row for row in unpinned_mls_complexes(session)}
    saved = 0
    skipped_pinned = 0
    skipped_absent = 0
    skipped_no_point = 0
    now = datetime.now(UTC)
    for item in complexes:
        if not isinstance(item, dict):
            skipped_no_point += 1
            continue
        key = str(item.get("venue_key") or "")
        latitude = _coordinate(item.get("latitude"), -90, 90)
        longitude = _coordinate(item.get("longitude"), -180, 180)
        if not key or latitude is None or longitude is None:
            skipped_no_point += 1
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
        f"saved={saved} skipped_pinned={skipped_pinned} skipped_absent={skipped_absent} skipped_no_point={skipped_no_point}",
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
        "--apply",
        action="store_true",
        help="Save the dry-run snapshot as manual pins. Does not call Geoapify.",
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
