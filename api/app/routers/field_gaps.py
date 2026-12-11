"""Admin lists for MLS city gaps, unpinned complexes, and TBD games.

The handler only reads. It does not write pins, cities, venue names, or field names.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.auth import require_admin, require_bearer
from app.database import get_session
from app.field_gaps import FieldGaps, read_field_gaps

router = APIRouter(tags=["field-gaps"])


@router.get("/admin/field-gaps", response_model=FieldGaps)
def read_admin_field_gaps(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    token: Annotated[str, Depends(require_bearer)],
) -> FieldGaps:
    """Read the three lists from the database for this request."""

    require_admin(session, token)
    response.headers["cache-control"] = "private, no-store"
    return read_field_gaps(session)
