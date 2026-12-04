"""Score-only refresh for games kicking off today.

Reads stored flights and writes status, home_score, and away_score. Does not
download the season, insert teams or games, or rebuild standings.

From the repository root: cd api && python refresh_scores.py
"""

from __future__ import annotations

import sys

from app.score_refresh import run


def main() -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
