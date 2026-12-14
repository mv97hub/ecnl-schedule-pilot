"""Club crests copied into Postgres and published from premiergamedayhq.com.

`club.logo_url` stays the feed string. JSON logo fields use the public URL only
when a `club_logo` row exists. A page view does not download from the image host.
"""

from __future__ import annotations

import hashlib
import urllib.request
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from io import BytesIO
from typing import Annotated
from urllib.parse import quote, urlsplit, urlunsplit

from PIL import Image

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.database import engine, ensure_logo_columns, get_session
from app.models import Club, ClubLogo, ScheduleTeam

PUBLIC_LOGO_ORIGIN = "https://www.premiergamedayhq.com"
LOGO_CACHE_CONTROL = "public, max-age=604800"
PLACEHOLDER_LOGO = "/assets/img/club-account.svg"
CREST_HOST = "s3.amazonaws.com"
CREST_PREFIX = "/images.totalglobalsports.com/"
_CREST_HOSTS = {
    "s3.amazonaws.com": "/images.totalglobalsports.com/",
    "kitman.imgix.net": "/",
}
_LEAGUE_MARKS = ("mls-next", "mls-crest", "mls_crest", "mlslogo")
_MIN_LOGO_BYTES = 24
_MAX_LOGO_BYTES = 1_000_000
SHARE_CREST_PX = 74
SHARE_CREST_MAX_PIXELS = 4_000_000
SHARE_SKIPPED = b""

router = APIRouter()


def public_logo_url(club_id: int) -> str:
    return f"{PUBLIC_LOGO_ORIGIN}/logos/{int(club_id)}"


def published_logo_urls(session: Session, club_ids: Iterable[int | None]) -> dict[int, str]:
    """Public crest URL for each club that has a stored file."""

    ids = {int(club_id) for club_id in club_ids if club_id is not None}
    if not ids:
        return {}
    found = session.scalars(select(ClubLogo.club_id).where(ClubLogo.club_id.in_(ids))).all()
    return {int(club_id): public_logo_url(int(club_id)) for club_id in found}


def club_logos(session: Session, teams: list[ScheduleTeam]) -> dict[int, str | None]:
    urls = published_logo_urls(session, (team.club_id for team in teams))
    return {team.id: urls.get(team.club_id) if team.club_id is not None else None for team in teams}


def club_logo(session: Session, team: ScheduleTeam) -> str | None:
    return club_logos(session, [team]).get(team.id)


def copyable_crest_url(value: str | None) -> str | None:
    """An https club crest, or None for a placeholder, a league mark, or a foreign host."""

    text = (value or "").strip()
    if not text:
        return None
    parsed = urlsplit(text)
    host = (parsed.hostname or "").lower()
    prefix = _CREST_HOSTS.get(host)
    if parsed.scheme != "https" or prefix is None or not parsed.path.startswith(prefix):
        return None
    path = parsed.path.casefold()
    if not path.endswith((".png", ".jpg", ".jpeg")):
        return None
    if any(mark in path for mark in _LEAGUE_MARKS):
        return None
    return text


def drops_stored_crest(value: str | None) -> bool:
    text = (value or "").strip()
    return text == "" or text == PLACEHOLDER_LOGO


def share_crest_png(body: bytes) -> bytes | None:
    """74px PNG for the share card. The stored original is left unchanged.

    A file that is not a real image, or whose pixel count would blow up memory,
    returns None. Callers keep the original bytes.
    """

    previous_limit = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = SHARE_CREST_MAX_PIXELS
    try:
        with Image.open(BytesIO(body)) as image:
            frame = image.convert("RGBA")
            frame.thumbnail((SHARE_CREST_PX, SHARE_CREST_PX), Image.Resampling.LANCZOS)
            out = BytesIO()
            frame.save(out, format="PNG")
            png = out.getvalue()
    except Exception:
        return None
    finally:
        Image.MAX_IMAGE_PIXELS = previous_limit
    if len(png) < _MIN_LOGO_BYTES:
        return None
    return png


def image_kind(body: bytes) -> str | None:
    """PNG or JPEG under 1 MB. Same bounds the away-day card already uses."""

    if len(body) < _MIN_LOGO_BYTES or len(body) > _MAX_LOGO_BYTES:
        return None
    if body[:4] == b"\x89PNG":
        return "image/png"
    if body[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return None


def _request_url(url: str) -> str:
    """Percent-encode spaces and other unsafe characters in the path and query.

    The feed string stored on the club stays unchanged. Encoding is only for
    the download. `http.client` rejects a space as a control character.
    """

    parts = urlsplit(url)
    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            quote(parts.path, safe="/%"),
            quote(parts.query, safe="=&%+"),
            "",
        )
    )


def fetch_logo_bytes(url: str) -> bytes | None:
    """Download one crest. A URL that cannot be fetched returns None."""

    try:
        request = urllib.request.Request(
            _request_url(url),
            headers={"Accept": "image/png, image/jpeg", "User-Agent": "ecnl-schedule-pilot"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read(_MAX_LOGO_BYTES + 1)
    except Exception:
        return None


def _logo_plan(
    entries: Iterable[tuple[int, str | None]],
    stored_urls: dict[int, str],
) -> tuple[list[int], dict[str, list[int]]]:
    """Club ids whose file should be deleted, and URLs that still need a download."""

    deletes: list[int] = []
    pending: dict[str, list[int]] = {}
    for club_id, logo_url in entries:
        if drops_stored_crest(logo_url):
            if club_id in stored_urls:
                deletes.append(club_id)
            continue
        url = copyable_crest_url(logo_url)
        if url is None or stored_urls.get(club_id) == url:
            continue
        pending.setdefault(url, []).append(club_id)
    return deletes, pending


def _download_crests(
    pending: dict[str, list[int]],
    fetch: Callable[[str], bytes | None],
) -> list[tuple[int, str, str, str, bytes, datetime]]:
    """One request at a time. A rejected or failed URL is skipped so the job continues."""

    fetched_at = datetime.now(UTC)
    writes: list[tuple[int, str, str, str, bytes, datetime]] = []
    for url, club_ids in pending.items():
        try:
            body = fetch(url)
        except Exception:
            continue
        kind = image_kind(body) if body is not None else None
        if body is None or kind is None:
            continue
        digest = hashlib.sha256(body).hexdigest()
        for club_id in club_ids:
            writes.append((club_id, url, kind, digest, body, fetched_at))
    return writes


def _apply_club_logos(
    session: Session,
    deletes: list[int],
    writes: list[tuple[int, str, str, str, bytes, datetime]],
) -> None:
    if deletes:
        for row in session.scalars(select(ClubLogo).where(ClubLogo.club_id.in_(deletes))):
            session.delete(row)
    if not writes:
        return
    existing = {
        int(row.club_id): row
        for row in session.scalars(select(ClubLogo).where(ClubLogo.club_id.in_([item[0] for item in writes])))
    }
    for club_id, url, kind, digest, body, fetched_at in writes:
        share_png = share_crest_png(body)
        row = existing.get(club_id)
        if row is None:
            row = ClubLogo(
                club_id=club_id,
                source_url=url,
                sha256=digest,
                content_type=kind,
                image_bytes=body,
                share_png=share_png,
                fetched_at=fetched_at,
            )
            session.add(row)
            existing[club_id] = row
        else:
            row.source_url = url
            row.sha256 = digest
            row.content_type = kind
            row.image_bytes = body
            row.share_png = share_png
            row.fetched_at = fetched_at


def backfill_share_crests(session: Session) -> int:
    """Write share_png from image_bytes already stored on club_logo.

    Does not download and does not run on a share request or on API startup.
    One logo at a time. The club id is printed, and an empty share_png marker
    is committed, before that logo's image_bytes are read. A file larger than
    the crest limit is marked and not loaded. A file that cannot be decoded
    keeps the empty marker, so the next run does not load it again. Each logo
    is its own commit. Prints `stored=<running total>` after each logo. The
    share card draws initials until a real small copy is stored.
    """

    pending = list(
        session.execute(
            select(ClubLogo.club_id, func.octet_length(ClubLogo.image_bytes))
            .where(ClubLogo.share_png.is_(None))
            .order_by(ClubLogo.club_id)
        ).all()
    )
    stored = 0
    if not pending:
        print(f"stored={stored}", flush=True)
        return stored
    for club_id, size in pending:
        club_id = int(club_id)
        print(f"club={club_id}", flush=True)
        marked = session.execute(
            update(ClubLogo)
            .where(ClubLogo.club_id == club_id, ClubLogo.share_png.is_(None))
            .values(share_png=SHARE_SKIPPED)
        )
        session.commit()
        if marked.rowcount != 1:
            print(f"stored={stored}", flush=True)
            continue
        length = int(size or 0)
        png: bytes | None = None
        if _MIN_LOGO_BYTES <= length <= _MAX_LOGO_BYTES:
            body = session.scalar(select(ClubLogo.image_bytes).where(ClubLogo.club_id == club_id))
            session.expire_all()
            try:
                png = share_crest_png(bytes(body)) if body else None
            finally:
                del body
        if png is not None:
            session.execute(update(ClubLogo).where(ClubLogo.club_id == club_id).values(share_png=png))
            session.commit()
            stored += 1
        session.expire_all()
        print(f"stored={stored}", flush=True)
    return stored


def sync_club_logos(
    session: Session,
    clubs: list[Club],
    *,
    fetch: Callable[[str], bytes | None] = fetch_logo_bytes,
) -> None:
    """Copy crest bytes for these clubs. One request at a time, unique URLs only.

    A failed download leaves the previous file in place. An empty feed value or
    the generic account icon deletes the stored file. Other URLs are left alone.
    """

    entries = [(int(club.id), club.logo_url) for club in clubs if club.id is not None]
    club_ids = [club_id for club_id, _logo_url in entries]
    stored_urls: dict[int, str] = {}
    if club_ids:
        for club_id, source_url in session.execute(
            select(ClubLogo.club_id, ClubLogo.source_url).where(ClubLogo.club_id.in_(club_ids))
        ):
            stored_urls[int(club_id)] = source_url
    deletes, pending = _logo_plan(entries, stored_urls)
    _apply_club_logos(session, deletes, _download_crests(pending, fetch))


def copy_club_logos() -> None:
    """Copy crests for every stored club. Called at the end of the reference pull.

    The read finishes before the downloads, so the database is not held open
    while each crest is fetched.
    """

    ensure_logo_columns()
    with Session(engine) as session:
        entries = [(int(club.id), club.logo_url) for club in session.scalars(select(Club)).all()]
        stored_urls = {
            int(club_id): source_url
            for club_id, source_url in session.execute(select(ClubLogo.club_id, ClubLogo.source_url))
        }
    deletes, pending = _logo_plan(entries, stored_urls)
    writes = _download_crests(pending, fetch_logo_bytes)
    if not deletes and not writes:
        return
    with Session(engine) as session:
        _apply_club_logos(session, deletes, writes)
        session.commit()


@router.get("/logos/{club_id}/card")
def club_logo_card(club_id: int, session: Annotated[Session, Depends(get_session)]) -> Response:
    """Stored 74px PNG. Missing thumbnails are not resized on this request.

    Reads share_png only. An empty marker means the original was skipped, and
    this request does not load image_bytes.
    """

    if club_id < 1:
        raise HTTPException(status_code=404, detail="Logo not found")
    share_png = session.scalar(select(ClubLogo.share_png).where(ClubLogo.club_id == club_id))
    if not share_png:
        raise HTTPException(status_code=404, detail="Logo not found")
    return Response(content=bytes(share_png), media_type="image/png", headers={"Cache-Control": LOGO_CACHE_CONTROL})


@router.get("/logos/{club_id}")
def club_logo_file(club_id: int, session: Annotated[Session, Depends(get_session)]) -> Response:
    row = session.get(ClubLogo, club_id)
    if row is None or club_id < 1:
        raise HTTPException(status_code=404, detail="Logo not found")
    return Response(content=bytes(row.image_bytes), media_type=row.content_type, headers={"Cache-Control": LOGO_CACHE_CONTROL})
