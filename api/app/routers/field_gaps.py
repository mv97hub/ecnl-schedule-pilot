"""Admin lists for MLS city gaps, unpinned complexes, and TBD games.

One response is a single page of each list. Saving a blank-city location
writes city and state on the MLS games in that group. It does not write pins,
venue names, field names, or scores.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.auth import require_admin, require_bearer
from app.database import get_session
from app.field_gaps import (
    MAX_PAGE,
    BlankCitySave,
    BlankCitySaveResult,
    CityInputError,
    FieldGaps,
    read_field_gaps,
    save_blank_city,
)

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
