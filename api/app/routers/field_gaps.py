"""Admin lists for MLS city gaps, unpinned complexes, and TBD games.

One response is a single page of each list. Saving a blank-city location
writes city and state on the MLS games in that group. A blank-city pin writes
a manual pin and does not change games. Combining checked rows writes the
complex name and a peeled pitch. It does not write city, state, or scores.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.auth import require_admin, require_bearer
from app.database import get_session
from app.field_gaps import (
    MAX_PAGE,
    BlankCityPin,
    BlankCityPinResult,
    BlankCitySave,
    BlankCitySaveResult,
    CityInputError,
    ComplexMerge,
    ComplexMergeResult,
    FieldGaps,
    merge_listed_complexes,
    read_field_gaps,
    save_blank_city,
    save_blank_city_pin,
)
from app.venue_corrections import ComplexNameError

router = APIRouter(tags=["field-gaps"])


@router.get("/admin/field-gaps", response_model=FieldGaps)
def read_admin_field_gaps(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    token: Annotated[str, Depends(require_bearer)],
    blank_page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    complex_page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
    tbd_page: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 1,
) -> FieldGaps:
    """Read one page of each list from the database for this request."""

    require_admin(session, token)
    response.headers["cache-control"] = "private, no-store"
    return read_field_gaps(session, blank_page=blank_page, complex_page=complex_page, tbd_page=tbd_page)


@router.post("/admin/field-gaps", response_model=BlankCitySaveResult)
def save_admin_blank_city(
    payload: BlankCitySave,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    token: Annotated[str, Depends(require_bearer)],
) -> BlankCitySaveResult:
    """Write city and state onto the blank-city MLS games at one complex."""

    require_admin(session, token)
    response.headers["cache-control"] = "private, no-store"
    try:
        updated = save_blank_city(session, payload.location, payload.city, payload.state)
    except CityInputError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return BlankCitySaveResult(updated=updated)


@router.post("/admin/field-gaps/pin", response_model=BlankCityPinResult)
def save_admin_blank_city_pin(
    payload: BlankCityPin,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    token: Annotated[str, Depends(require_bearer)],
) -> BlankCityPinResult:
    """Store a manual pin for one blank-city MLS complex. Games stay as stored."""

    require_admin(session, token)
    response.headers["cache-control"] = "private, no-store"
    saved = save_blank_city_pin(session, payload.location, payload.latitude, payload.longitude)
    if not saved:
        raise HTTPException(status_code=404, detail="No blank-city MLS games matched that location.")
    return BlankCityPinResult(saved=saved)


@router.post("/admin/field-gaps/merge", response_model=ComplexMergeResult)
def merge_admin_complexes(
    payload: ComplexMerge,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    token: Annotated[str, Depends(require_bearer)],
) -> ComplexMergeResult:
    """Combine checked field-gap rows into one complex name."""

    require_admin(session, token)
    response.headers["cache-control"] = "private, no-store"
    try:
        return merge_listed_complexes(session, payload.locations, payload.venue_keys, payload.complex_name)
    except ComplexNameError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
