"""The nine MLS pin rows this cleanup deletes, and the two it keeps.

The places list keys a game with `split_venue`. After the bare-number peel,
the eight IMG children and the numbered Crocker miss share a key that already
has a row. Those nine rows are leftovers. The parent IMG pin and the blank-city
Crocker miss stay. The San Francisco Crocker row is a different complex and is
not in either list.
"""

from __future__ import annotations

IMG_PARENT_KEY = "img academy field|south bradenton|FL"
CROCKER_KEEP_KEY = "crocker amazon soccer field||"
CROCKER_DROP_KEY = "crocker amazon soccer field - 5||"
UNTOUCHED_KEY = "crocker amazon soccer|san francisco|CA"

IMG_CHILD_KEYS = (
    "img academy field - 1|south bradenton|FL",
    "img academy field - 6|south bradenton|FL",
    "img academy field - 7|south bradenton|FL",
    "img academy field - 8|south bradenton|FL",
    "img academy field - 11|south bradenton|FL",
    "img academy field - 12|south bradenton|FL",
    "img academy field - 15|south bradenton|FL",
    "img academy field - 16|south bradenton|FL",
)

DELETE_KEYS = frozenset(IMG_CHILD_KEYS) | {CROCKER_DROP_KEY}
KEEP_KEYS = frozenset({IMG_PARENT_KEY, CROCKER_KEEP_KEY})

_COMPARE = (
    "venue_name",
    "city",
    "state",
    "status",
    "provider",
    "place_id",
    "formatted_address",
    "geocode_kind",
    "pin_rule",
)


def same_pin(live: dict, saved: dict) -> bool:
    """True when a stored pin still matches the snapshot that would restore it."""

    for key in _COMPARE:
        if (live.get(key) or None) != (saved.get(key) or None):
            return False
    return _same_coord(live.get("latitude"), saved.get("latitude")) and _same_coord(live.get("longitude"), saved.get("longitude"))


def _same_coord(live: object, saved: object) -> bool:
    if live is None or saved is None:
        return live is None and saved is None
    try:
        return abs(float(live) - float(saved)) < 1e-9
    except (TypeError, ValueError):
        return False
