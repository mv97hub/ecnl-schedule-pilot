import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import SQLModel

from app.database import (
    SessionLocal,
    engine,
    ensure_account_columns,
    ensure_capture_columns,
    ensure_location_columns,
    ensure_logo_columns,
    ensure_mls_columns,
    ensure_result_columns,
    ensure_source_columns,
)
from app.locations import backfill_typed_tip_coordinates
from app.locations import router as locations_router
from app.logos import router as logos_router
from app.models import Base
from app.routers.auth import router as auth_router
from app.routers.clubs import router as clubs_router
from app.routers.contributions import router as contributions_router
from app.routers.data_refresh import router as data_refresh_router
from app.routers.field_gaps import router as field_gaps_router
from app.routers.head_to_head import router as head_to_head_router
from app.routers.history import router as history_router
from app.routers.ingest import router as ingest_router
from app.routers.issues import router as issues_router
from app.routers.mobile import router as mobile_router
from app.routers.standings import router as standings_router
from app.routers.teams import router as teams_router
from app.routers.users import router as users_router
from app.telemetry import configure


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(engine)
    SQLModel.metadata.create_all(engine)
    ensure_result_columns()
    ensure_source_columns()
    ensure_capture_columns()
    ensure_mls_columns()
    ensure_location_columns()
    ensure_account_columns()
    ensure_logo_columns()
    try:
        with SessionLocal() as session:
            backfill_typed_tip_coordinates(session)
    except Exception:
        # A geocode or database miss must not stop the API. The tip stays saved without a pin.
        pass
    yield


def allowed_origins() -> list[str]:
    """Local dev origins, plus comma-separated ALLOWED_ORIGINS when set."""
    origins = ["http://localhost:3000", "http://127.0.0.1:3000"]
    for piece in os.environ.get("ALLOWED_ORIGINS", "").split(","):
        origin = piece.strip()
        if origin and origin != "*" and origin not in origins:
            origins.append(origin)
    return origins


app = FastAPI(title="ECNL Boys Southeast Schedule", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(users_router)
app.include_router(history_router)
app.include_router(contributions_router)
app.include_router(issues_router)
app.include_router(field_gaps_router)
app.include_router(data_refresh_router)
app.include_router(teams_router)
app.include_router(mobile_router)
app.include_router(standings_router)
app.include_router(head_to_head_router)
app.include_router(clubs_router)
app.include_router(logos_router)
app.include_router(locations_router)
app.include_router(ingest_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


configure(app)
