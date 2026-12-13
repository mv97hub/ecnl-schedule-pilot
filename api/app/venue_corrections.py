"""Hand-set MLS complex names the schedule refresh keeps.

An admin combine stores each published location name with the complex name.
The next Kitman upsert reads those rows and writes the complex onto
venue_name, with a peeled pitch on field_name. City, state, scores, and
teams are not stored here. A name with no row is unchanged.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.normalizer import split_venue, stored_mls_place
from app.models import VenueNameCorrection

MLS_SOURCE = "mls-assist"
_SEPARATORS = " \t-–—#"
_SUFFIX = re.compile(
    r"""
    (?:
        \s*[-–—]\s*(?:(?:field|fld|pitch|court|turf|grass|ntc)\s+)?\#?\s*[A-Za-z]?\d+[A-Za-z]?(?:\s+turf)?
        |
        \s+\#\s*[A-Za-z0-9]+
        |
        \s+(?:field|fld|pitch|court)\s*\#?\s*[A-Za-z0-9]+
    )
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)
_FORMAT = frozenset({"11v11", "9v9", "7v7", "5v5"})


class ComplexNameError(ValueError):
    """The submitted complex name cannot be stored."""


def collapse(value: str | None) -> str:
    return " ".join((value or "").replace("\xa0", " ").split())


def name_key(value: str | None) -> str:
    text = collapse(value)
    folded = text.casefold()
    if len(folded) != len(text):
        return folded[:160]
    return text.casefold()[:160]


def corrected_complex_name(raw: str) -> str:
    """Complex name with a trailing field number removed.

    `split_venue` peels `Field 2` and `Field - 11`. A bare ` - 5` or
    ` - Field 5 Turf` is removed here too. `11v11` and a street stay in the
    name. TBD is rejected.
    """

    text = collapse(raw)
    if not text or text.casefold() == "tbd" or len(text) > 160 or not re.search(r"[A-Za-z]", text):
        raise ComplexNameError("Enter a complex name.")
    peeled, number = split_venue(text)
    cleaned = collapse(peeled or text)
    if not number:
        stripped = collapse(_SUFFIX.sub("", cleaned).strip(_SEPARATORS))
        if stripped and stripped.casefold() != "tbd" and re.search(r"[A-Za-z]", stripped):
            cleaned = stripped
    if not cleaned or cleaned.casefold() == "tbd" or len(cleaned) > 160 or not re.search(r"[A-Za-z]", cleaned):
        raise ComplexNameError("Enter a complex name.")
    return cleaned


def trailing_pitch(venue_name: str | None) -> str | None:
    """Pitch still sitting on a venue name. None when the name has no pitch.

    A stored field name is not read here. `11v11` is a format, not a pitch.
    A comma means the tail is an address and stays off the pitch.
    """

    text = collapse(venue_name)
    if not text:
        return None
    _name, number = split_venue(text)
    if number:
        return number[:160]
    match = _SUFFIX.search(text)
    if match is None:
        return None
    label = text[match.start() :].strip(_SEPARATORS)
    if not label or "," in label or len(label) > 40 or re.search(r"\d", label) is None:
        return None
    if label.casefold() in _FORMAT:
        return None
    return label[:160]


def pitch_for_rename(venue_name: str | None, field_name: str | None) -> str | None:
    """Pitch to write. None leaves the stored field name alone."""

    if collapse(field_name):
        return None
    return trailing_pitch(venue_name)


def apply_name_correction(raw: str | None, corrections: dict[str, str]) -> tuple[str, str | None]:
    """Complex and pitch for one published MLS location name.

    An empty correction map returns the same pair `stored_mls_place` does.
    """

    venue_name, field_name = stored_mls_place(raw)
    if not corrections:
        return venue_name, field_name
    corrected = corrections.get(name_key(raw))
    if corrected is None:
        peeled_key = name_key(venue_name)
        if peeled_key and peeled_key != name_key(raw):
            corrected = corrections.get(peeled_key)
    if not corrected:
        return venue_name, field_name
    pitch = field_name or trailing_pitch(raw)
    return corrected[:160], pitch


def load_name_corrections(session: Session) -> dict[str, str]:
    rows = session.scalars(select(VenueNameCorrection).where(VenueNameCorrection.source == MLS_SOURCE)).all()
    return {row.name_key: row.complex_name for row in rows}


def remember_corrections(session: Session, published_names: Iterable[str], complex_name: str) -> None:
    """Remember each published spelling. A later row for the same spelling replaces the complex."""

    stored = complex_name[:160]
    seen: set[str] = set()
    for published in published_names:
        key = name_key(published)
        if not key or key in seen:
            continue
        seen.add(key)
        row = session.get(VenueNameCorrection, (MLS_SOURCE, key))
        if row is None:
            session.add(VenueNameCorrection(source=MLS_SOURCE, name_key=key, complex_name=stored))
        else:
            row.complex_name = stored
