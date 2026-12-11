#!/usr/bin/env python3
"""Delete the eight IMG child pins and the numbered Crocker miss.

The parent pin `img academy field|south bradenton|FL` already has the
coordinate the children share. The blank-city Crocker miss stays. This script
does not geocode, does not call Geoapify or Google Maps, does not refresh the
schedule, and does not change a game, a score, a standing, a city, or a surface.

From the api directory, against the database in the process environment:

    python scripts/rekey_mls_bare_field_pins.py
    python scripts/rekey_mls_bare_field_pins.py --apply

Restore the nine deleted rows from the snapshot committed with this change.
A kept row that is still present is left as it is. A kept row that is missing
is inserted again. Scores, standings, cities, and game rows are not written.

    python scripts/rekey_mls_bare_field_pins.py --restore

The snapshot is `scripts/snapshots/mls-field-cleanup-2026-12-11.json`. It was
read from production before any write. `crocker amazon soccer|san francisco|CA`
is not in the snapshot and is not deleted or inserted.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.mls_pin_rekey import DELETE_KEYS, KEEP_KEYS, UNTOUCHED_KEY, same_pin
from app.models import LocationWriteEvent, VenueFieldPoint, VenueRating, VenueRecommendation

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-field-cleanup-2026-12-11.json"
_REFERENCE_MODELS = (VenueRating, VenueRecommendation, LocationWriteEvent)


def _load() -> dict:
    payload = json.loads(SNAPSHOT.read_text())
    deleted = payload["pins_deleted"]
    kept = payload["pins_kept"]
    deleted_keys = {row["venue_key"] for row in deleted}
    kept_keys = {row["venue_key"] for row in kept}
    if deleted_keys != DELETE_KEYS or kept_keys != KEEP_KEYS:
        raise SystemExit("Snapshot pin keys do not match the nine rows this script is allowed to change.")
    if UNTOUCHED_KEY in deleted_keys or UNTOUCHED_KEY in kept_keys:
        raise SystemExit("Snapshot includes the San Francisco Crocker row. This script will not run.")
    return payload


def _live(row: VenueFieldPoint) -> dict:
    return {
        "venue_key": row.venue_key,
        "venue_name": row.venue_name,
        "city": row.city,
        "state": row.state,
        "status": row.status,
        "provider": row.provider,
        "place_id": row.place_id,
        "formatted_address": row.formatted_address,
        "latitude": row.latitude,
        "longitude": row.longitude,
        "geocode_kind": row.geocode_kind,
        "pin_rule": row.pin_rule,
    }


def _references(session: Session, key: str) -> int:
    total = 0
    for model in _REFERENCE_MODELS:
        total += int(session.scalar(select(func.count()).select_from(model).where(model.venue_key == key)) or 0)
    return total


def _insert(session: Session, saved: dict) -> None:
    session.add(
        VenueFieldPoint(
            venue_key=saved["venue_key"],
            venue_name=saved["venue_name"],
            city=saved["city"],
            state=saved["state"],
            status=saved["status"],
            provider=saved.get("provider"),
            place_id=saved.get("place_id"),
            formatted_address=saved.get("formatted_address"),
            latitude=saved.get("latitude"),
            longitude=saved.get("longitude"),
            geocode_kind=saved.get("geocode_kind"),
            pin_rule=saved.get("pin_rule"),
            fetched_at=datetime.fromisoformat(saved["fetched_at"].replace("Z", "+00:00")),
        )
    )


def _apply(session: Session, payload: dict, write: bool) -> int:
    deleted = payload["pins_deleted"]
    kept = payload["pins_kept"]
    for saved in kept:
        row = session.get(VenueFieldPoint, saved["venue_key"])
        if row is None or not same_pin(_live(row), saved):
            raise SystemExit(f"Kept pin {saved['venue_key']} is missing or no longer matches the snapshot. Nothing was deleted.")
    pending: list[str] = []
    for saved in deleted:
        row = session.get(VenueFieldPoint, saved["venue_key"])
        if row is None:
            continue
        if not same_pin(_live(row), saved):
            raise SystemExit(f"Pin {saved['venue_key']} no longer matches the snapshot. Nothing was deleted.")
        if _references(session, saved["venue_key"]):
            raise SystemExit(f"Pin {saved['venue_key']} has a rating, tip, or write event. Nothing was deleted.")
        pending.append(saved["venue_key"])
    print(f"pins to delete={len(pending)} already gone={len(deleted) - len(pending)}", flush=True)
    if not write:
        print("Dry run. Pass --apply to delete those rows.", flush=True)
        return 0
    for key in pending:
        row = session.get(VenueFieldPoint, key)
        if row is not None:
            session.delete(row)
    session.commit()
    print(f"deleted={len(pending)}", flush=True)
    print("Restore with: python scripts/rekey_mls_bare_field_pins.py --restore", flush=True)
    return 0


def _restore(session: Session, payload: dict, write: bool) -> int:
    inserted = 0
    for saved in payload["pins_deleted"]:
        row = session.get(VenueFieldPoint, saved["venue_key"])
        if row is None:
            inserted += 1
            if write:
                _insert(session, saved)
            continue
        if not same_pin(_live(row), saved):
            raise SystemExit(f"Pin {saved['venue_key']} is present and differs from the snapshot. It was left in place.")
    for saved in payload["pins_kept"]:
        row = session.get(VenueFieldPoint, saved["venue_key"])
        if row is None:
            inserted += 1
            if write:
                _insert(session, saved)
            continue
        print(f"kept pin left as stored: {saved['venue_key']}", flush=True)
    print(f"pins to insert={inserted}", flush=True)
    if not write:
        print("Dry run. Pass --restore to insert the missing snapshot rows.", flush=True)
        return 0
    session.commit()
    print(f"inserted={inserted}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Delete the eight IMG child pins and the numbered Crocker miss.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="Delete the nine snapshot rows whose keys still match.")
    group.add_argument("--restore", action="store_true", help="Insert snapshot rows that are missing. Do not overwrite a row that is present.")
    args = parser.parse_args(argv)
    payload = _load()
    session = SessionLocal()
    try:
        if args.restore:
            return _restore(session, payload, True)
        return _apply(session, payload, args.apply)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
