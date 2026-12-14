#!/usr/bin/env python3
"""Write a 74px share crest from bytes already stored on club_logo.

Reads `image_bytes` in batches of about 25. Does not download, and does not
resize on a share request or when the API starts. Each batch is committed
before the next, so a dropped shell keeps finished work.

From the API directory:

    python3 -u scripts/backfill_share_crests.py

Prints `starting` before any database work, then `stored=<running total>`
after each batch. A logo that still has no small copy is drawn as initials.
The original file is left as it is.
"""

from __future__ import annotations

import sys
from pathlib import Path

print("starting", flush=True)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal, ensure_logo_columns
from app.logos import backfill_share_crests


def main() -> int:
    ensure_logo_columns()
    session = SessionLocal()
    try:
        backfill_share_crests(session)
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
