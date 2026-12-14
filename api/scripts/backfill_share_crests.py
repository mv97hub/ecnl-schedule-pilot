#!/usr/bin/env python3
"""Write a 74px share crest from bytes already stored on club_logo.

Reads `image_bytes`. Does not download, and does not resize on a share
request or when the API starts. Run once after the column is deployed:

    python scripts/backfill_share_crests.py

A logo that still has no small copy is drawn as initials on the share card.
The original file is left as it is.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal, ensure_logo_columns
from app.logos import backfill_share_crests


def main() -> int:
    ensure_logo_columns()
    session = SessionLocal()
    try:
        stored = backfill_share_crests(session)
        session.commit()
    finally:
        session.close()
    print(f"stored={stored}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
