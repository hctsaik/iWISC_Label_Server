"""
main.py — iWISC FastAPI service entry point.

Run with:
    uvicorn main:app --port 8765 --reload

Swagger UI: http://localhost:8765/docs

Environment variables:
    IWSC_BASE_URL   Base URL used in download_url responses (default: http://localhost:8765)
"""

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import deps
from routers.tasks import router as tasks_router
from storage.sqlite_repo import SQLiteTaskRepository
from storage.local_store import LocalFileStore

_TEST_ZIPS_DIR = Path(__file__).parent / "test_zips"
_BASE_URL = os.getenv("IWSC_BASE_URL", "http://localhost:8765")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    repo = SQLiteTaskRepository()
    store = LocalFileStore(_TEST_ZIPS_DIR, _BASE_URL)
    repo.init()
    logger.info("Database initialized")
    seeded = repo.seed_if_empty(now)
    if seeded:
        logger.info("Seeded %d tasks into empty database", seeded)
    else:
        logger.info("Database already has data, skipping seed")
    deps.configure(repo, store)
    logger.info("iWISC service ready — base_url=%s", _BASE_URL)
    yield
    logger.info("iWISC service shutting down")


app = FastAPI(
    title="iWISC AOI External System",
    description=(
        "Simulates the iWISC AOI external system. "
        "Provides task management and annotation result reception APIs "
        "for CIM platform integration testing."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(tasks_router, tags=["Tasks"])


@app.exception_handler(RuntimeError)
async def runtime_error_handler(request, exc: RuntimeError):
    logger.error("Unhandled RuntimeError: %s", exc)
    return JSONResponse(status_code=500, content={"detail": str(exc)})


@app.get("/health", tags=["Health"])
def health():
    """Quick health check — returns service status."""
    return {"status": "ok", "service": "iWISC"}
