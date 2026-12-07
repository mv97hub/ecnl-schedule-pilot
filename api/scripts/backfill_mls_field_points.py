#!/usr/bin/env python3
"""Pin MLS fields to the complex, not the city center.

Do not run this from the schedule cron, and do not run it against production
from an unattended machine. It calls Geoapify with GEOAPIFY_API_KEY and writes
to the database in DATABASE_URL. The key is not printed. A saved pin is not
verified. This pass does not read Google Maps.

From the api directory:

    python scripts/backfill_mls_field_points.py --report reports/mls-field-geocode-review.md

A name that matches one saved city, such as Patton Park and Jacksonville, is
given that city and state. The park check then runs. A saved pin that is not
the named park, stadium, or school is replaced. A city, county, or state
center is dropped. A name that matches several cities stays blank. A name
that matches nothing is looked up on its own. Several places, or a city
center, stay blank.

To look up those unmatched names again after a miss:

    python scripts/backfill_mls_field_points.py --retry-failed

Names that already match one city are checked on every run.

To try named clubs only, and no other blank fields:

    python scripts/backfill_mls_field_points.py --clubs "Jacksonville FC" "Austin FC"

That searches the club name plus the home team's conference, takes the city
and state from the first result, then searches the field name with that city
and state. It writes only conference games where that club is home. A venue
named TBD is skipped. The same park check runs: one park, stadium, or school,
and a city center is dropped.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import SessionLocal
from app.mls_venues import pass_home_club_fields, pass_mls_fields


def main() -> int:
    parser = argparse.ArgumentParser(description="Copy known MLS cities and pin the field, not the city center.")
    parser.add_argument("--report", default="reports/mls-field-geocode-review.md")
    parser.add_argument("--sleep", type=float, default=0.2)
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Look up unmatched names again. A name that matches one city is checked either way.",
    )
    parser.add_argument(
        "--clubs",
        nargs="+",
        default=None,
        help="Only conference home games of these clubs. Does not scan every blank field.",
    )
    args = parser.parse_args()
    if args.clubs and args.retry_failed:
        parser.error("--clubs does not scan unmatched names")
    pause = {"ready": False}

    def before_lookup() -> None:
        if pause["ready"]:
            time.sleep(max(0.0, args.sleep))
        pause["ready"] = True

    if args.clubs:
        print("clubs=" + " | ".join(" ".join(name.split()) for name in args.clubs), flush=True)
    session = SessionLocal()
    try:
        if args.clubs:
            result = pass_home_club_fields(
                session,
                args.clubs,
                before_lookup=before_lookup,
                commit_each=True,
            )
        else:
            result = pass_mls_fields(
                session,
                retry_failed=args.retry_failed,
                before_lookup=before_lookup,
                commit_each=True,
            )
        session.commit()
    finally:
        session.close()

    print(
        "copied={copied} replaced={replaced} kept={kept} dropped_centroid={dropped_centroid} "
        "named_accepted={named_accepted} named_rejected={named_rejected} ambiguous={ambiguous} "
        "unavailable={unavailable}".format(
            copied=result.copied,
            replaced=result.replaced,
            kept=result.kept,
            dropped_centroid=result.dropped_centroid,
            named_accepted=result.named_accepted,
            named_rejected=result.named_rejected,
            ambiguous=result.ambiguous,
            unavailable=result.unavailable,
        ),
        flush=True,
    )
    if args.clubs:
        for line in result.lines:
            print(line, flush=True)
    report = Path(args.report)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(
        "\n".join(
            [
                "# MLS field geocode review",
                "",
                (
                    "Named clubs only. The city is the first result for the club and its conference. The park check then ran on that club's conference home games. TBD was skipped. A city center was not stored. None of these pins are verified."
                    if args.clubs
                    else "A known city was copied, then the park check ran. A replaced pin is the named park, stadium, or school. A city center was not stored. An ambiguous name was left blank. None of these pins are verified."
                ),
                "",
                f"Copied cities: {result.copied}. Replaced pins: {result.replaced}. Kept pins: {result.kept}. Dropped centroids: {result.dropped_centroid}.",
                f"New field matches: {result.named_accepted}. Unmatched left blank: {result.named_rejected}. Several cities: {result.ambiguous}. Unavailable: {result.unavailable}.",
                "",
                *(result.lines or ["- None."]),
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"Wrote {report.resolve()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
