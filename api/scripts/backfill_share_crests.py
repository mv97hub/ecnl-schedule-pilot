#!/usr/bin/env python3
"""Write a 74px share crest from bytes already stored on club_logo.

One logo at a time. Does not download, and does not resize on a share
request or when the API starts. Prints the club id and commits an empty
share marker before reading that logo's image_bytes. A file that is too
large or cannot be decoded keeps the marker, so the next run skips it.
Each logo is its own commit.

From the API directory:

    python3 -u scripts/backfill_share_crests.py

Prints `starting` before any database work, then `club=<id>` and
`stored=<running total>` for each logo. A logo that still has no small
copy is drawn as initials. The original file is left as it is.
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
