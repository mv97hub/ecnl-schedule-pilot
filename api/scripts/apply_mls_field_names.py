#!/usr/bin/env python3
"""Store the peeled MLS pitch on field_name without a schedule refresh.

Reads each MLS game's current venue_name. When `split_venue` peels a pitch,
the complex is written to venue_name and the number is written to field_name.
A name that does not peel is left alone, so a second run does not clear a
pitch that was already stored. TBD stays TBD with a null field_name.

This script does not change city, state, surface, scores, status, standings,
or any ECNL game. It does not geocode and it does not download Kitman.

From the api directory, against the database in the process environment:

    python scripts/apply_mls_field_names.py
    python scripts/apply_mls_field_names.py --apply

Restore the venue_name and field_name values captured before any write.
Only those two columns are set, and only on mls-assist rows whose id is in
the snapshot. A game created later is not deleted. Scores and standings are
not written.

    python scripts/apply_mls_field_names.py --restore

The snapshot is `scripts/snapshots/mls-field-cleanup-2026-12-11.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.ingestion.normalizer import mls_field_assignment
from app.mls_next import SOURCE
from app.models import ScheduleGame

SNAPSHOT = Path(__file__).resolve().parent / "snapshots" / "mls-field-cleanup-2026-12-11.json"


def _load_games() -> list[dict]:
    payload = json.loads(SNAPSHOT.read_text())
    games = payload["games"]
    if not games:
        raise SystemExit("Snapshot has no games.")
    return games


def _apply(session: Session, write: bool) -> int:
    rows = session.scalars(select(ScheduleGame).where(ScheduleGame.source == SOURCE)).all()
    pending: list[tuple[int, str, str | None]] = []
    for game in rows:
        assigned = mls_field_assignment(game.venue_name, game.field_name)
        if assigned is None or game.id is None:
            continue
        name, pitch = assigned
        pending.append((int(game.id), name, pitch))
    print(f"mls games={len(rows)} venue rows to rewrite={len(pending)}", flush=True)
    if not write:
        print("Dry run. Pass --apply to write venue_name and field_name.", flush=True)
        return 0
    for game_id, name, pitch in pending:
        session.execute(
            update(ScheduleGame)
            .where(ScheduleGame.id == game_id, ScheduleGame.source == SOURCE)
            .values(venue_name=name, field_name=pitch)
        )
    session.commit()
    print(f"rewritten={len(pending)}", flush=True)
    print("Restore with: python scripts/apply_mls_field_names.py --restore", flush=True)
    return 0


def _restore(session: Session, write: bool) -> int:
    saved = _load_games()
    found = 0
    missing = 0
    for row in saved:
        game = session.get(ScheduleGame, int(row["id"]))
        if game is None or game.source != SOURCE:
            missing += 1
            continue
        found += 1
        if not write:
            continue
        session.execute(
            update(ScheduleGame)
            .where(ScheduleGame.id == int(row["id"]), ScheduleGame.source == SOURCE)
            .values(venue_name=row["venue_name"], field_name=row["field_name"])
        )
    print(f"snapshot games={len(saved)} matched={found} missing={missing}", flush=True)
    if not write:
        print("Dry run. Pass --restore to write venue_name and field_name from the snapshot.", flush=True)
        return 0
    session.commit()
    print(f"restored={found}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Store peeled MLS pitches on field_name.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true", help="Write venue_name and field_name on MLS rows that still contain a pitch.")
    group.add_argument("--restore", action="store_true", help="Put back snapshot venue_name and field_name. Does not touch scores.")
    args = parser.parse_args(argv)
    session = SessionLocal()
    try:
        if args.restore:
            return _restore(session, True)
        return _apply(session, args.apply)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())
