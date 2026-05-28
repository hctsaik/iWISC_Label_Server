import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import deps
from main import app
from storage.sqlite_repo import SQLiteTaskRepository
from storage.local_store import LocalFileStore

# Seed task IDs mirror seed_data in sqlite_repo
SEED_IDS = [
    "IWSC-2026-001",
    "IWSC-2026-002",
    "IWSC-2026-003",
    "IWSC-2026-004",
    "IWSC-2026-005",
]

# Only 001 gets a ZIP so tests can exercise both the "has zip" and "no zip" paths
TASK_WITH_ZIP = "IWSC-2026-001"
TASK_WITHOUT_ZIP = "IWSC-2026-002"


def _make_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("annotations.json", '{"images":[],"annotations":[]}')
    return buf.getvalue()


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    """
    Fully isolated test client:
    - SQLite in a temp file (never touches the dev iwsc.db)
    - One ZIP file present for TASK_WITH_ZIP only
    - lifespan's deps.configure() is patched out so our overrides aren't overwritten
    """
    # Create test ZIP
    zip_dir = tmp_path / "zips"
    zip_dir.mkdir()
    (zip_dir / f"{TASK_WITH_ZIP}.zip").write_bytes(_make_zip())

    # Set up isolated repo & store
    repo = SQLiteTaskRepository(db_path=str(tmp_path / "test.db"))
    store = LocalFileStore(zip_dir, "http://testserver")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    repo.init()
    repo.seed_if_empty(now)

    # Prevent lifespan from overwriting our test deps
    monkeypatch.setattr(deps, "configure", lambda r, s: None)

    # Wire test instances via dependency_overrides (takes precedence over Depends)
    app.dependency_overrides[deps.get_task_repo] = lambda: repo
    app.dependency_overrides[deps.get_file_store] = lambda: store

    with TestClient(app) as c:
        yield c

    app.dependency_overrides.clear()
