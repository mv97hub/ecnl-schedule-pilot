from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.clubs import club_detail, search_clubs
from app.database import get_session
from app.schemas import ClubDetailOut, ClubListItemOut

router = APIRouter()


@router.get("/clubs", response_model=list[ClubListItemOut])
def list_clubs(
    session: Annotated[Session, Depends(get_session)],
    q: str | None = Query(default=None, description="Case-insensitive substring of the club name"),
    include_all: bool = Query(default=False, alias="all", description="Return every matching club instead of the short list"),
    league: str | None = Query(default=None, description="ecnl or mls-next. Omitted stays on ECNL and ECNL-RL."),
) -> list[ClubListItemOut]:
    try:
        from app.standings import league_key

        league_key(league)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return search_clubs(session, q, limit=-1 if include_all else None, league=league)


@router.get("/clubs/{club_key}", response_model=ClubDetailOut)
def read_club(club_key: str, session: Annotated[Session, Depends(get_session)]) -> ClubDetailOut:
    detail = club_detail(session, club_key)
    if detail is None:
        raise HTTPException(status_code=404, detail="Club not found")
    return detail
