#!/usr/bin/env python3
"""Store a map point on tips that already have an address and no coordinates.

Uses GEOAPIFY_API_KEY and the database from the API's Postgres settings.
The key is not printed. A miss leaves that tip without a pin. The typed
address is not rewritten.

From the api directory:

    python scripts/backfill_tip_coordinates.py

The API also runs this once when it starts.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal
from app.locations import backfill_typed_tip_coordinates


def main() -> int:
    session = SessionLocal()
    try:
        stored = backfill_typed_tip_coordinates(session)
    finally:
        session.close()
    print(f"stored={stored}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
