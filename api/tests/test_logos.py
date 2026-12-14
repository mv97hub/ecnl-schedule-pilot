"""Crest download rules and the public logo URL."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from http.client import HTTPConnection, InvalidURL
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.database import engine, ensure_logo_columns
from app.logos import PLACEHOLDER_LOGO, backfill_share_crests, fetch_logo_bytes, share_crest_png, sync_club_logos
from app.main import app
from app.models import Base, Club, ClubLogo, ScheduleTeam

HOST = "https://s3.amazonaws.com/images.totalglobalsports.com/ClubImages/Logos"
PNG_CLUB = 910001401
JPEG_CLUB = 910001402
SHARED_CLUB = 910001403
KEPT_CLUB = 910001411
FRESH_CLUB = 910001412
PLACEHOLDER_CLUB = 910001421
EMPTY_CLUB = 910001422
BLANK_CLUB = 910001423
SKIP_CLUB = 910001431
CHANGED_CLUB = 910001432
OTHER_CLUB = 910001433
FILED_CLUB = 910001451
MISSING_CLUB = 910001452
ARL_CLUB = 910001461
NEXT_CLUB = 910001462
SHARE_CLUB = 910001471
BATCH_RED = 910001481
BATCH_GREEN = 910001482
BATCH_BLUE = 910001483
BATCH_BAD = 910001484
BATCH_HUGE = 910001485
ARL_LOGO = (
    "https://s3.amazonaws.com/images.totalglobalsports.com/PlayerForm/"
    "Thomas_Griffin_bee0acf7e2a84c378d3d08368546c844_ARL LOGO.png"
)
CLUB_IDS = (
    PNG_CLUB,
    JPEG_CLUB,
    SHARED_CLUB,
    KEPT_CLUB,
    FRESH_CLUB,
    PLACEHOLDER_CLUB,
    EMPTY_CLUB,
    BLANK_CLUB,
    SKIP_CLUB,
    CHANGED_CLUB,
    OTHER_CLUB,
    FILED_CLUB,
    MISSING_CLUB,
    ARL_CLUB,
    NEXT_CLUB,
    SHARE_CLUB,
    BATCH_RED,
    BATCH_GREEN,
    BATCH_BLUE,
    BATCH_BAD,
    BATCH_HUGE,
)


def _png(size: int = 24) -> bytes:
    return b"\x89PNG" + b"\x00" * (size - 4)


def _jpeg(size: int = 24) -> bytes:
    return b"\xff\xd8\xff" + b"\x00" * (size - 3)


def _url(name: str) -> str:
    return f"{HOST}/{name}"


class LogoCopyTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        ensure_logo_columns()
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with Session(engine) as session:
            session.execute(delete(ClubLogo).where(ClubLogo.club_id.in_(CLUB_IDS)))
            session.execute(delete(ScheduleTeam).where(ScheduleTeam.name.like("Probe Logo %")))
            session.execute(delete(Club).where(Club.id.in_(CLUB_IDS)))
            session.commit()

    def _club(self, session: Session, club_id: int, logo_url: str | None, name: str | None = None) -> Club:
        club = session.get(Club, club_id)
        if club is None:
            club = Club(id=club_id, name=name or f"Probe Logo {club_id}")
            session.add(club)
        club.name = name or club.name
        club.logo_url = logo_url
        session.flush()
        return club

    def _sync(self, clubs: list[Club], payloads: dict[str, bytes | None]) -> list[str]:
        calls: list[str] = []

        def fetch(url: str) -> bytes | None:
            calls.append(url)
            return payloads.get(url)

        with Session(engine) as session:
            attached = [session.get(Club, club.id) for club in clubs]
            sync_club_logos(session, [club for club in attached if club is not None], fetch=fetch)
            session.commit()
        return calls

    def _stored(self, club_id: int) -> ClubLogo | None:
        with Session(engine) as session:
            row = session.get(ClubLogo, club_id)
            if row is None:
                return None
            row.image_bytes = bytes(row.image_bytes)
            row.share_png = bytes(row.share_png) if row.share_png is not None else None
            session.expunge(row)
            return row

    def test_png_and_jpeg_are_stored_once_per_url(self) -> None:
        png_url = _url("shared.png")
        jpeg_url = _url("mark.jpg")
        png = _png()
        jpeg = _jpeg()
        ignored = "https://example.com/not-a-crest.png"
        with Session(engine) as session:
            self._club(session, PNG_CLUB, png_url)
            self._club(session, SHARED_CLUB, png_url)
            self._club(session, JPEG_CLUB, jpeg_url)
            self._club(session, SKIP_CLUB, ignored)
            session.commit()

        calls = self._sync(
            [self._stored_club(PNG_CLUB), self._stored_club(SHARED_CLUB), self._stored_club(JPEG_CLUB), self._stored_club(SKIP_CLUB)],
            {png_url: png, jpeg_url: jpeg, ignored: _png()},
        )

        self.assertEqual(calls, [png_url, jpeg_url])
        stored_png = self._stored(PNG_CLUB)
        stored_shared = self._stored(SHARED_CLUB)
        stored_jpeg = self._stored(JPEG_CLUB)
        assert stored_png is not None and stored_shared is not None and stored_jpeg is not None
        self.assertEqual(bytes(stored_png.image_bytes), png)
        self.assertEqual(stored_png.content_type, "image/png")
        self.assertEqual(stored_png.source_url, png_url)
        self.assertEqual(len(stored_png.sha256), 64)
        self.assertEqual(bytes(stored_shared.image_bytes), png)
        self.assertEqual(stored_shared.sha256, stored_png.sha256)
        self.assertEqual(bytes(stored_jpeg.image_bytes), jpeg)
        self.assertEqual(stored_jpeg.content_type, "image/jpeg")
        self.assertIsNone(self._stored(SKIP_CLUB))

    def test_size_and_type_keep_the_previous_file(self) -> None:
        ok_url = _url("ok.png")
        tiny_url = _url("tiny.png")
        huge_url = _url("huge.png")
        gif_url = _url("gif.png")
        exact_url = _url("exact.png")
        original = _png(32)
        exact = _png(1_000_000)
        with Session(engine) as session:
            self._club(session, KEPT_CLUB, ok_url)
            self._club(session, FRESH_CLUB, huge_url)
            session.commit()

        self._sync([self._stored_club(KEPT_CLUB), self._stored_club(FRESH_CLUB)], {ok_url: original, huge_url: _png(1_000_001)})
        self.assertEqual(bytes(self._require(KEPT_CLUB).image_bytes), original)
        self.assertIsNone(self._stored(FRESH_CLUB))

        with Session(engine) as session:
            kept = self._require_club(session, KEPT_CLUB)
            kept.logo_url = tiny_url
            session.commit()
        self._sync([self._stored_club(KEPT_CLUB)], {tiny_url: _png(23)})
        self.assertEqual(self._require(KEPT_CLUB).source_url, ok_url)
        self.assertEqual(bytes(self._require(KEPT_CLUB).image_bytes), original)

        with Session(engine) as session:
            kept = self._require_club(session, KEPT_CLUB)
            kept.logo_url = huge_url
            session.commit()
        self._sync([self._stored_club(KEPT_CLUB)], {huge_url: _png(1_000_001)})
        self.assertEqual(self._require(KEPT_CLUB).source_url, ok_url)

        with Session(engine) as session:
            kept = self._require_club(session, KEPT_CLUB)
            kept.logo_url = gif_url
            session.commit()
        self._sync([self._stored_club(KEPT_CLUB)], {gif_url: b"GIF89a" + b"\x00" * 18})
        self.assertEqual(self._require(KEPT_CLUB).source_url, ok_url)
        self.assertEqual(self._require(KEPT_CLUB).content_type, "image/png")

        with Session(engine) as session:
            kept = self._require_club(session, KEPT_CLUB)
            kept.logo_url = exact_url
            session.commit()
        calls = self._sync([self._stored_club(KEPT_CLUB)], {exact_url: exact})
        self.assertEqual(calls, [exact_url])
        self.assertEqual(self._require(KEPT_CLUB).source_url, exact_url)
        self.assertEqual(bytes(self._require(KEPT_CLUB).image_bytes), exact)

    def test_placeholder_and_empty_feed_delete_the_file(self) -> None:
        url = _url("account.png")
        png = _png()
        with Session(engine) as session:
            self._club(session, PLACEHOLDER_CLUB, url)
            self._club(session, EMPTY_CLUB, url)
            self._club(session, BLANK_CLUB, url)
            session.commit()
        self._sync(
            [self._stored_club(PLACEHOLDER_CLUB), self._stored_club(EMPTY_CLUB), self._stored_club(BLANK_CLUB)],
            {url: png},
        )
        self.assertIsNotNone(self._stored(PLACEHOLDER_CLUB))

        with Session(engine) as session:
            self._require_club(session, PLACEHOLDER_CLUB).logo_url = PLACEHOLDER_LOGO
            self._require_club(session, EMPTY_CLUB).logo_url = ""
            self._require_club(session, BLANK_CLUB).logo_url = None
            session.commit()
        calls = self._sync(
            [self._stored_club(PLACEHOLDER_CLUB), self._stored_club(EMPTY_CLUB), self._stored_club(BLANK_CLUB)],
            {url: png},
        )
        self.assertEqual(calls, [])
        self.assertIsNone(self._stored(PLACEHOLDER_CLUB))
        self.assertIsNone(self._stored(EMPTY_CLUB))
        self.assertIsNone(self._stored(BLANK_CLUB))

    def test_unchanged_url_is_skipped_and_changed_url_is_refreshed(self) -> None:
        first = _url("first.png")
        second = _url("second.jpg")
        failed = _url("failed.jpg")
        png = _png(40)
        jpeg = _jpeg(40)
        with Session(engine) as session:
            self._club(session, CHANGED_CLUB, first)
            self._club(session, OTHER_CLUB, first)
            session.commit()
        self._sync([self._stored_club(CHANGED_CLUB)], {first: png})
        self.assertIsNone(self._stored(OTHER_CLUB))
        fetched_at = self._require(CHANGED_CLUB).fetched_at

        calls = self._sync([self._stored_club(CHANGED_CLUB), self._stored_club(OTHER_CLUB)], {first: _png(48)})
        self.assertEqual(calls, [first])
        self.assertEqual(bytes(self._require(CHANGED_CLUB).image_bytes), png)
        self.assertEqual(self._require(CHANGED_CLUB).fetched_at, fetched_at)
        self.assertEqual(bytes(self._require(OTHER_CLUB).image_bytes), _png(48))

        with Session(engine) as session:
            self._require_club(session, CHANGED_CLUB).logo_url = second
            session.commit()
        calls = self._sync([self._stored_club(CHANGED_CLUB)], {second: jpeg})
        self.assertEqual(calls, [second])
        refreshed = self._require(CHANGED_CLUB)
        self.assertEqual(refreshed.source_url, second)
        self.assertEqual(refreshed.content_type, "image/jpeg")
        self.assertEqual(bytes(refreshed.image_bytes), jpeg)

        with Session(engine) as session:
            self._require_club(session, CHANGED_CLUB).logo_url = failed
            session.commit()
        calls = self._sync([self._stored_club(CHANGED_CLUB)], {failed: None})
        self.assertEqual(calls, [failed])
        kept = self._require(CHANGED_CLUB)
        self.assertEqual(kept.source_url, second)
        self.assertEqual(bytes(kept.image_bytes), jpeg)

    def test_logo_fields_use_the_public_url_only_when_a_file_exists(self) -> None:
        source = _url("filed.png")
        png = _png()
        with Session(engine) as session:
            filed = self._club(session, FILED_CLUB, source, name="Probe Logo Filed")
            missing = self._club(session, MISSING_CLUB, source, name="Probe Logo Missing")
            session.add_all(
                (
                    ScheduleTeam(
                        name="Probe Logo Filed",
                        age_group="U13",
                        tier="ECNL",
                        conference="Probe Logo East",
                        city="Jacksonville",
                        state="FL",
                        gender="boys",
                        club_id=FILED_CLUB,
                    ),
                    ScheduleTeam(
                        name="Probe Logo Missing",
                        age_group="U13",
                        tier="ECNL",
                        conference="Probe Logo East",
                        city="Tampa",
                        state="FL",
                        gender="boys",
                        club_id=MISSING_CLUB,
                    ),
                )
            )
            session.commit()
            filed_id = filed.id
            missing_id = missing.id
        self._sync([self._stored_club(FILED_CLUB)], {source: png})
        public = f"https://www.premiergamedayhq.com/logos/{FILED_CLUB}"

        with TestClient(app) as client:
            teams = client.get("/teams", params={"q": "Probe Logo"}).json()
            clubs = client.get("/clubs", params={"q": "Probe Logo"}).json()
            detail = client.get(f"/clubs/{FILED_CLUB}")
            logo = client.get(f"/logos/{FILED_CLUB}")
            missing_logo = client.get(f"/logos/{MISSING_CLUB}")
            absent = client.get("/logos/910001499")

        by_club = {row["club_id"]: row["logo_url"] for row in teams}
        self.assertEqual(by_club[FILED_CLUB], public)
        self.assertIsNone(by_club[MISSING_CLUB])
        by_name = {row["name"]: row["logo_url"] for row in clubs}
        self.assertEqual(by_name["Probe Logo Filed"], public)
        self.assertIsNone(by_name["Probe Logo Missing"])
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["logo_url"], public)
        self.assertEqual(logo.status_code, 200)
        self.assertEqual(logo.headers["cache-control"], "public, max-age=604800")
        self.assertEqual(logo.headers["content-type"], "image/png")
        self.assertEqual(logo.content, png)
        self.assertEqual(client.get(f"/logos/{FILED_CLUB}/card").status_code, 404)
        self.assertIsNone(self._require(FILED_CLUB).share_png)
        self.assertEqual(missing_logo.status_code, 404)
        self.assertEqual(absent.status_code, 404)
        with Session(engine) as session:
            self.assertEqual(session.get(Club, filed_id).logo_url, source)
            self.assertEqual(session.get(Club, missing_id).logo_url, source)

    def test_arl_logo_filename_with_a_space_is_percent_encoded(self) -> None:
        """The production failure was a space in this PlayerForm filename."""

        raw_path = urlsplit(ARL_LOGO).path
        connection = HTTPConnection("s3.amazonaws.com")
        with self.assertRaises(InvalidURL):
            connection._validate_path(raw_path)

        requested: list[str] = []

        class _Body:
            def read(self, _size: int) -> bytes:
                return _png()

            def __enter__(self) -> "_Body":
                return self

            def __exit__(self, *_args: object) -> bool:
                return False

        def urlopen(request: object, timeout: int = 20) -> _Body:
            requested.append(str(getattr(request, "selector")))
            return _Body()

        with patch("app.logos.urllib.request.urlopen", urlopen):
            body = fetch_logo_bytes(ARL_LOGO)

        self.assertEqual(body, _png())
        self.assertEqual(len(requested), 1)
        self.assertNotIn(" ", requested[0])
        self.assertIn("Thomas_Griffin_bee0acf7e2a84c378d3d08368546c844_ARL%20LOGO.png", requested[0])
        connection._validate_path(requested[0])

        def fetch(url: str) -> bytes | None:
            if url == ARL_LOGO:
                raise InvalidURL(
                    "URL can't contain control characters. "
                    "'/images.totalglobalsports.com/PlayerForm/"
                    "Thomas_Griffin_bee0acf7e2a84c378d3d08368546c844_ARL LOGO.png' "
                    "(found at least ' ')"
                )
            return _png()

        with Session(engine) as session:
            self._club(session, ARL_CLUB, ARL_LOGO, name="Probe Logo ARL")
            self._club(session, NEXT_CLUB, _url("next.png"), name="Probe Logo Next")
            session.commit()
        with Session(engine) as session:
            sync_club_logos(session, [self._stored_club(ARL_CLUB), self._stored_club(NEXT_CLUB)], fetch=fetch)
            session.commit()
        self.assertIsNone(self._stored(ARL_CLUB))
        stored = self._require(NEXT_CLUB)
        self.assertEqual(stored.source_url, _url("next.png"))
        self.assertEqual(bytes(stored.image_bytes), _png())

    def test_share_crest_is_stored_once_beside_the_original(self) -> None:
        from io import BytesIO

        from PIL import Image

        source = _url("share-crest.png")
        image = Image.new("RGBA", (200, 80), (20, 40, 180, 255))
        original_file = BytesIO()
        image.save(original_file, format="PNG")
        original = original_file.getvalue()
        with Session(engine) as session:
            self._club(session, SHARE_CLUB, source, name="Probe Logo Share")
            session.commit()
        calls = self._sync([self._stored_club(SHARE_CLUB)], {source: original})
        self.assertEqual(calls, [source])
        stored = self._require(SHARE_CLUB)
        self.assertEqual(bytes(stored.image_bytes), original)
        self.assertIsNotNone(stored.share_png)
        thumb = bytes(stored.share_png)
        self.assertNotEqual(thumb, original)
        self.assertTrue(thumb.startswith(b"\x89PNG"))
        opened = Image.open(BytesIO(thumb))
        self.assertLessEqual(opened.size[0], 74)
        self.assertLessEqual(opened.size[1], 74)
        self.assertEqual(max(opened.size), 74)

        with TestClient(app) as client:
            full = client.get(f"/logos/{SHARE_CLUB}")
            card = client.get(f"/logos/{SHARE_CLUB}/card")
        self.assertEqual(full.content, original)
        self.assertEqual(full.headers["content-type"], "image/png")
        self.assertEqual(card.status_code, 200)
        self.assertEqual(card.headers["content-type"], "image/png")
        self.assertEqual(card.content, thumb)

        with Session(engine) as session:
            row = session.get(ClubLogo, SHARE_CLUB)
            assert row is not None
            row.share_png = None
            session.commit()
        with Session(engine) as session:
            backfill_share_crests(session)
            session.commit()
        restored = self._require(SHARE_CLUB)
        self.assertEqual(bytes(restored.image_bytes), original)
        self.assertIsNotNone(restored.share_png)
        again = share_crest_png(original)
        self.assertEqual(bytes(restored.share_png), again)
        with Session(engine) as session:
            filled_again = backfill_share_crests(session)
            session.commit()
        self.assertEqual(filled_again, 0)

    def test_backfill_commits_one_logo_and_skips_a_file_it_cannot_read(self) -> None:
        from PIL import Image
        from sqlalchemy import event, select

        from app.logos import SHARE_SKIPPED

        colors = {
            BATCH_RED: (180, 0, 0, 255),
            BATCH_GREEN: (0, 160, 0, 255),
            BATCH_BLUE: (0, 0, 180, 255),
        }
        originals: dict[int, bytes] = {}
        with Session(engine) as session:
            for club_id, color in colors.items():
                image = Image.new("RGBA", (120, 40), color)
                file = BytesIO()
                image.save(file, format="PNG")
                originals[club_id] = file.getvalue()
            originals[BATCH_BAD] = _png()
            originals[BATCH_HUGE] = b"\x89PNG" + b"\x00" * (1_000_001 - 4)
            for club_id, body in originals.items():
                self._club(session, club_id, _url(f"batch-{club_id}.png"), name=f"Probe Logo Batch {club_id}")
                session.add(
                    ClubLogo(
                        club_id=club_id,
                        source_url=_url(f"batch-{club_id}.png"),
                        sha256="b" * 64,
                        content_type="image/png",
                        image_bytes=body,
                        share_png=None,
                        fetched_at=datetime.now(UTC),
                    )
                )
            session.commit()

        output = StringIO()
        loaded: list[tuple[int, bytes | None, bool]] = []

        def before_execute(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ARG001
            lowered = " ".join(statement.lower().split())
            if "select" not in lowered or "octet_length" in lowered or "bytes" not in lowered:
                return
            values = list(parameters.values()) if isinstance(parameters, dict) else list(parameters or ())
            if len(values) != 1:
                return
            club_id = int(values[0])
            with Session(engine) as check:
                marker = check.scalar(select(ClubLogo.share_png).where(ClubLogo.club_id == club_id))
            loaded.append((club_id, bytes(marker) if marker is not None else None, f"club={club_id}\n" in output.getvalue() or output.getvalue().rstrip().endswith(f"club={club_id}")))

        event.listen(engine, "before_cursor_execute", before_execute)
        try:
            with redirect_stdout(output):
                with Session(engine) as session:
                    stored = backfill_share_crests(session)
        finally:
            event.remove(engine, "before_cursor_execute", before_execute)

        self.assertEqual(stored, 3)
        lines = output.getvalue().splitlines()
        self.assertEqual(
            lines,
            [
                f"club={BATCH_RED}",
                "stored=1",
                f"club={BATCH_GREEN}",
                "stored=2",
                f"club={BATCH_BLUE}",
                "stored=3",
                f"club={BATCH_BAD}",
                "stored=3",
                f"club={BATCH_HUGE}",
                "stored=3",
            ],
        )
        loaded_ids = [club_id for club_id, _marker, _printed in loaded]
        self.assertEqual(loaded_ids, [BATCH_RED, BATCH_GREEN, BATCH_BLUE, BATCH_BAD])
        self.assertNotIn(BATCH_HUGE, loaded_ids)
        for club_id, marker, printed in loaded:
            self.assertEqual(marker, SHARE_SKIPPED)
            self.assertTrue(printed, club_id)
        for club_id in colors:
            row = self._require(club_id)
            self.assertEqual(bytes(row.image_bytes), originals[club_id])
            self.assertTrue(bytes(row.share_png).startswith(b"\x89PNG"))
        for club_id in (BATCH_BAD, BATCH_HUGE):
            self.assertEqual(self._require(club_id).share_png, SHARE_SKIPPED)
        with TestClient(app) as client:
            self.assertEqual(client.get(f"/logos/{BATCH_BAD}/card").status_code, 404)
            self.assertEqual(client.get(f"/logos/{BATCH_HUGE}/card").status_code, 404)
            self.assertEqual(client.get(f"/logos/{BATCH_HUGE}").content, originals[BATCH_HUGE])

        loaded.clear()
        event.listen(engine, "before_cursor_execute", before_execute)
        try:
            with redirect_stdout(StringIO()):
                with Session(engine) as session:
                    again = backfill_share_crests(session)
        finally:
            event.remove(engine, "before_cursor_execute", before_execute)
        self.assertEqual(again, 0)
        self.assertEqual(loaded, [])

        with Session(engine) as session:
            for club_id in colors:
                row = session.get(ClubLogo, club_id)
                assert row is not None
                row.share_png = None
            session.commit()

        def disconnect(body: bytes) -> bytes | None:
            if body == originals[BATCH_GREEN]:
                raise RuntimeError("disconnected")
            return share_crest_png(body)

        with patch("app.logos.share_crest_png", disconnect), redirect_stdout(StringIO()):
            with Session(engine) as session:
                with self.assertRaises(RuntimeError):
                    backfill_share_crests(session)
        self.assertTrue(bytes(self._require(BATCH_RED).share_png).startswith(b"\x89PNG"))
        self.assertEqual(self._require(BATCH_GREEN).share_png, SHARE_SKIPPED)
        self.assertIsNone(self._require(BATCH_BLUE).share_png)

        seen: list[int] = []

        def watch(conn, cursor, statement, parameters, context, executemany) -> None:  # noqa: ARG001
            lowered = " ".join(statement.lower().split())
            if "select" not in lowered or "octet_length" in lowered or "bytes" not in lowered:
                return
            values = list(parameters.values()) if isinstance(parameters, dict) else list(parameters or ())
            if len(values) == 1:
                seen.append(int(values[0]))

        event.listen(engine, "before_cursor_execute", watch)
        try:
            with redirect_stdout(StringIO()):
                with Session(engine) as session:
                    resumed = backfill_share_crests(session)
        finally:
            event.remove(engine, "before_cursor_execute", watch)
        self.assertEqual(resumed, 1)
        self.assertIn(BATCH_BLUE, seen)
        self.assertNotIn(BATCH_GREEN, seen)
        self.assertNotIn(BATCH_HUGE, seen)
        self.assertTrue(bytes(self._require(BATCH_BLUE).share_png).startswith(b"\x89PNG"))
        self.assertEqual(self._require(BATCH_GREEN).share_png, SHARE_SKIPPED)

    def test_backfill_script_prints_starting_before_database_work(self) -> None:
        script = Path(__file__).resolve().parents[1] / "scripts" / "backfill_share_crests.py"
        env = os.environ.copy()
        env.update(
            {
                "POSTGRES_USER": "ecnl",
                "POSTGRES_PASSWORD": "ecnl",
                "POSTGRES_HOST": "127.0.0.1",
                "POSTGRES_PORT": "1",
                "POSTGRES_DB": "ecnl",
            }
        )
        result = subprocess.run(
            [sys.executable, "-u", str(script)],
            cwd=script.parent.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stdout.startswith("starting\n"), result.stdout)
        self.assertNotIn("stored=", result.stdout)

    def _stored_club(self, club_id: int) -> Club:
        with Session(engine) as session:
            club = session.get(Club, club_id)
            assert club is not None
            session.expunge(club)
            return club

    def _require(self, club_id: int) -> ClubLogo:
        row = self._stored(club_id)
        assert row is not None
        return row

    def _require_club(self, session: Session, club_id: int) -> Club:
        club = session.get(Club, club_id)
        assert club is not None
        return club


if __name__ == "__main__":
    unittest.main()
