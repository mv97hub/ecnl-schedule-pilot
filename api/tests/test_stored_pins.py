"""Signed-out field pins: stored points only, home and away, no geocode."""

from __future__ import annotations

import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from sqlmodel import SQLModel

from app.database import engine
from app.locations import make_venue_key
from app.main import app
from app.models import Base, VenueFieldPoint

PREFIX = "Probe Stored Pin"


def _pin(name: str, city: str, state: str, *, status: str, latitude: float | None, longitude: float | None) -> VenueFieldPoint:
    return VenueFieldPoint(
        venue_key=make_venue_key(name, city, state),
        venue_name=name,
        city=city,
        state=state,
        status=status,
        latitude=latitude,
        longitude=longitude,
        pin_rule="manual",
        fetched_at=datetime.now(UTC),
    )


class StoredPinTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.create_all(engine)
        SQLModel.metadata.create_all(engine)
        self._cleanup()

    def tearDown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        with engine.begin() as connection:
            if connection.execute(text("SELECT to_regclass('public.venue_field_point')")).scalar() is None:
                return
            connection.execute(
                text("DELETE FROM venue_field_point WHERE venue_name LIKE :prefix"),
                {"prefix": f"{PREFIX}%"},
            )

    def test_away_and_home_use_the_stored_pin_and_nothing_is_geocoded(self) -> None:
        home_key = make_venue_key(f"{PREFIX} Home Park", "Probeville", "FL")
        away_key = make_venue_key(f"{PREFIX} Rival Stadium", "Rivalton", "GA")
        with Session(engine) as session:
            session.add_all(
                (
                    _pin(f"{PREFIX} Home Park", "Probeville", "FL", status="found", latitude=30.2, longitude=-81.6),
                    _pin(f"{PREFIX} Rival Stadium", "Rivalton", "GA", status="found", latitude=32.1, longitude=-81.1),
                    _pin(f"{PREFIX} Missed Park", "Savannah", "GA", status="miss", latitude=33.0, longitude=-81.0),
                )
            )
            session.commit()
            before = session.scalar(select(func.count()).select_from(VenueFieldPoint))

        with TestClient(app) as client:
            with patch("app.locations.lookup_field_pin", side_effect=AssertionError("geocode")):
                opened = client.post("/locations/map/pins", json={})
                self.assertEqual(opened.status_code, 200, opened.text)
                self.assertEqual(opened.json()["fields"], [])
                body = client.post(
                    "/locations/map/pins",
                    json={
                        "places": [
                            {"venue_name": f"{PREFIX} Home Park", "city": "Probeville", "state": "FL"},
                            {"venue_name": f"{PREFIX} Rival Stadium - Field 2", "city": "Rivalton", "state": "GA"},
                            {"venue_name": f"{PREFIX} Missed Park", "city": "Savannah", "state": "GA"},
                            {"venue_name": "TBD", "city": "Probeville", "state": "FL"},
                            {"venue_name": f"{PREFIX} Nowhere", "city": "Probeville", "state": "FL"},
                        ]
                    },
                )
                self.assertEqual(body.status_code, 200, body.text)

        payload = body.json()
        self.assertEqual(
            [(row["venue_name"], row["latitude"], row["longitude"], row["status"]) for row in payload["fields"]],
            [
                (f"{PREFIX} Home Park", 30.2, -81.6, "found"),
                (f"{PREFIX} Rival Stadium - Field 2", 32.1, -81.1, "found"),
            ],
        )
        self.assertEqual(payload["fields"][0]["venue_key"], home_key)
        self.assertEqual(payload["fields"][1]["venue_key"], away_key)
        self.assertNotIn("33.0", body.text)

        with Session(engine) as session:
            after = session.scalar(select(func.count()).select_from(VenueFieldPoint))
            self.assertEqual(before, after)
            missed = session.get(VenueFieldPoint, make_venue_key(f"{PREFIX} Missed Park", "Savannah", "GA"))
            self.assertIsNotNone(missed)
            assert missed is not None
            self.assertEqual(missed.status, "miss")
            self.assertEqual(missed.latitude, 33.0)


if __name__ == "__main__":
    unittest.main()
