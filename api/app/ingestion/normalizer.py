"""Turn raw venue and team strings into the values stored on an ingested game."""

from __future__ import annotations

import hashlib
import re
from datetime import date

_FIELD_SPLIT = re.compile(
    r"""
    ^(?P<complex>.+?)
    (?:
        \s*\#\s*(?P<hash>[A-Za-z0-9]+)
        |
        \s*[-–—]\s*(?:field|fld|pitch|court)\s*\#?\s*(?P<dashed>[A-Za-z0-9]+)
        |
        \s+(?:field|fld|pitch|court)\s*\#?\s*(?P<word>[A-Za-z0-9]+)
    )
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_ECNL_SUFFIX = re.compile(r"\s+ECNL(?:\s+B\d{4}(?:/\d{2,4})?)?\s*$", re.IGNORECASE)
_BIRTH_YEAR = re.compile(r"\s+B\d{4}(?:/\d{2,4})?\s*$", re.IGNORECASE)
_TRAILING_AGE = re.compile(r"\s+U\d{2}(?:/\d{2})?\s*$", re.IGNORECASE)
_TRAILING_DASH = re.compile(r"\s+-\s*$")
_SHOWCASE = re.compile(r"\b(?:showcase|tournament|classic|festival)\b", re.IGNORECASE)
_CITY_STATE = re.compile(r"^(?P<body>.*?),\s*(?P<city>[^,]+),\s*(?P<state>[A-Za-z]{2})\s*$")
_FIELD_TOKEN = re.compile(
    r"^(?:(?:field|fld|pitch|court)\s*\#?\s*|#\s*)(?P<field>[A-Za-z0-9]+)$",
    re.IGNORECASE,
)
# "IMG Academy Field - 11". The complex already ends in field, pitch, or court.
# Plurals and "fld" match the phone label so the API key and that label agree.
_TRAILING_NUMBER = re.compile(
    r"^(?P<complex>.+?)\s*[-–—]\s*#?\s*(?P<number>[A-Za-z]?\d+[A-Za-z]?)\s*$"
)
_TRAILING_PLACE_WORD = re.compile(
    r"\b(?:fields|field|fld|pitches|pitch|courts|court)\s*$",
    re.IGNORECASE,
)


def split_venue(raw: str) -> tuple[str, str]:
    """Split a venue into the complex and the pitch number.

    `Central Park #3`, `Matt Park - Field 2`, and `Park Field 3` use the
    original split. A trailing dash-number is peeled only when the remaining
    name ends in field, pitch, or court, including the plural and `fld`.
    `IMG Academy Field - 11` becomes `IMG Academy Field` and `11`.
    `Atlanta United Training Ground - 5` and `Station - 12` stay whole.
    """

    text = " ".join((raw or "").replace("\xa0", " ").split())
    if not text:
        return "", ""
    match = _FIELD_SPLIT.match(text)
    if match is None:
        trailing = _TRAILING_NUMBER.match(text)
        if trailing is None:
            return text, ""
        complex_name = trailing.group("complex").strip(" \t-–—")
        if not complex_name or _TRAILING_PLACE_WORD.search(complex_name) is None:
            return text, ""
        return complex_name, trailing.group("number") or ""
    complex_name = match.group("complex").strip(" \t-–—")
    field_number = match.group("hash") or match.group("dashed") or match.group("word") or ""
    return complex_name, field_number


def complex_name(raw: str) -> str:
    """Complex used as a place name. The pitch number is not part of it."""

    text = " ".join((raw or "").replace("\xa0", " ").split())
    name, _number = split_venue(text)
    return name or text


def _bare_trailing_number(raw: str) -> str:
    """Number peeled only by the new dash rule. The older field split returns nothing here."""

    text = " ".join((raw or "").replace("\xa0", " ").split())
    if not text or _FIELD_SPLIT.match(text):
        return ""
    trailing = _TRAILING_NUMBER.match(text)
    if trailing is None:
        return ""
    name = trailing.group("complex").strip(" \t-–—")
    if not name or name.casefold() == "tbd" or _TRAILING_PLACE_WORD.search(name) is None:
        return ""
    return trailing.group("number") or ""


def display_field_name(venue_name: str | None, field_name: str | None) -> str | None:
    """Pitch to print beside a place.

    A stored field name wins. When the column is still empty, a bare trailing
    number such as `IMG Academy Field - 11` is shown so that peel does not
    drop the pitch. A name the older splitter already handled is left to the
    stored column.
    """

    stored = " ".join((field_name or "").replace("\xa0", " ").split())
    if stored:
        return stored
    return _bare_trailing_number(venue_name or "") or None


def stored_mls_place(raw: str | None) -> tuple[str, str | None]:
    """Complex and pitch stored for one MLS location name.

    The pitch is the number `split_venue` peeled. TBD stays TBD and keeps no
    pitch. City, state, and surface are not decided here.
    """

    text = " ".join((raw or "").replace("\xa0", " ").split()) or "TBD"
    name, number = split_venue(text)
    complex_name = (name or text)[:160]
    if not complex_name or complex_name.casefold() == "tbd":
        return "TBD", None
    pitch = (number or "")[:160] or None
    return complex_name, pitch


def mls_field_assignment(venue_name: str | None, field_name: str | None) -> tuple[str, str | None] | None:
    """New venue name and pitch when the stored name still contains one.

    Returns None when there is nothing to peel, including a second pass over
    a name that was already split. That pass must not clear a stored pitch.
    """

    name, pitch = stored_mls_place(venue_name)
    if pitch is None:
        return None
    current_name = " ".join((venue_name or "").replace("\xa0", " ").split())
    current_field = " ".join((field_name or "").replace("\xa0", " ").split()) or None
    if current_name == name and current_field == pitch:
        return None
    return name, pitch


def normalize_field_number(raw: str) -> str:
    text = " ".join((raw or "").split())
    if not text:
        return ""
    match = _FIELD_TOKEN.match(text)
    if match:
        return match.group("field")
    _complex_name, field_number = split_venue(f"Venue {text}")
    return field_number or text


def standardize_team_name(raw: str) -> str:
    """Collapse whitespace and drop a trailing ECNL age, birth year, or published dash.

    ECNL publishes some clubs with a trailing " -". That dash is not a different squad.
    Stripping it here makes team matching and the match key treat both spellings as one.
    """

    text = " ".join((raw or "").replace("\xa0", " ").split())
    text = _ECNL_SUFFIX.sub("", text)
    text = _BIRTH_YEAR.sub("", text)
    text = _TRAILING_AGE.sub("", text)
    text = _TRAILING_DASH.sub("", text)
    return " ".join(text.split()).strip()


def has_published_trailing_dash(raw: str) -> bool:
    """True when the stored name still ends in the published " -" after age suffixes."""

    text = " ".join((raw or "").replace("\xa0", " ").split())
    text = _ECNL_SUFFIX.sub("", text)
    text = _BIRTH_YEAR.sub("", text)
    text = _TRAILING_AGE.sub("", text)
    return " ".join(text.split()).endswith(" -")


def stored_team_name(raw: str) -> str:
    """Spelling written on the team row.

    A published trailing " -" is replaced by the standardized name. A dash in
    the middle of a name stays, and a name without that trailing dash is
    returned unchanged so it does not become a second club.
    """

    if not has_published_trailing_dash(raw):
        return raw
    cleaned = standardize_team_name(raw)
    return cleaned or str(raw).strip()


def looks_like_showcase(*parts: str) -> bool:
    return any(_SHOWCASE.search(part or "") for part in parts)


_NON_CONFERENCE = re.compile(
    r"\b(?:showcase|tournament|classic|festival|friendly|invitational|playoff|play-off|scout)\b",
    re.IGNORECASE,
)


def counts_as_conference(*parts: str) -> bool:
    """League group play counts. Showcase, playoff, friendly, and scout events do not."""

    return not any(_NON_CONFERENCE.search(part or "") for part in parts)


def public_competition_kind(is_conference_game: bool, competition_kind: str | None) -> str:
    """Conference games stay conference. Other rows use the stored national kind."""

    if is_conference_game:
        return "conference"
    kind = (competition_kind or "showcase").strip().casefold()
    if kind in {"showcase", "tournament", "playoff"}:
        return kind
    return "showcase"


def public_venue_type(is_conference_game: bool, event: str | None, side: str) -> str:
    """Home, Away, or Showcase. Installed clients reject any other word.

    Tournament and playoff stay on competition_kind. A non-conference game,
    and a conference row whose event text already looked like a showcase,
    still come back as Showcase.
    """

    if (not is_conference_game) or looks_like_showcase(event or ""):
        return "Showcase"
    return "Home" if side == "home" else "Away"


def split_location(raw: str) -> tuple[str, str, str]:
    """Return complex name, field number, and 'City, ST' peeled off the end."""

    text = " ".join((raw or "").replace("\xa0", " ").split())
    if not text:
        return "", "", ""
    venue = text
    city_state = ""
    match = _CITY_STATE.match(text)
    if match and not re.search(r"\d", match.group("city")):
        venue = match.group("body").strip(" \t-–—")
        city_state = f"{match.group('city').strip()}, {match.group('state').upper()}"
    complex_name, field_number = split_venue(venue)
    return complex_name, field_number, city_state


def build_match_key(game_date: date, home_name: str, away_name: str, age_group: str) -> str:
    """Identity of a match. Kickoff and field are left out so a re-import can change them."""

    home = standardize_team_name(home_name).casefold()
    away = standardize_team_name(away_name).casefold()
    age = " ".join((age_group or "Unknown").split()).casefold() or "unknown"
    payload = f"{game_date.isoformat()}|{home}|{away}|{age}"
    return hashlib.sha256(payload.encode()).hexdigest()
