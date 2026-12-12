"""Admin lists for MLS city gaps, unpinned complexes, and TBD games.

The handler only reads. It does not write pins, cities, venue names, or field names.
One response is a single page of each list.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.auth import require_admin, require_bearer
from app.database import get_session
from app.field_gaps import MAX_PAGE, FieldGaps, read_field_gaps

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
