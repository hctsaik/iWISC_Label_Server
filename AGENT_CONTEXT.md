# iWISC Simulator — Agent Context

This document provides complete system context for an AI agent implementing
integrations against, or extending, the iWISC AOI simulator service.
Read this before generating any code that touches this repository.

---

## System Role

This service simulates the iWISC AOI (Automated Optical Inspection) external system.
It is the **counterpart** to a CIM annotation platform. The CIM platform polls for tasks,
downloads ZIP packages, sends annotated results back. This simulator is the server side.

Production replacement path: SQLite → Oracle, local ZIP files → MinIO.
The storage abstraction layer (`storage/`) is designed for this exact swap.

---

## Repository Layout

```
main.py                  # FastAPI app, lifespan wires concrete backends into deps
deps.py                  # Module-level DI: configure() + get_task_repo() + get_file_store()
routers/
  tasks.py               # All HTTP endpoints; uses Depends(deps.get_*) — no direct DB access
storage/
  task_repo.py           # TaskRepository ABC + TaskStatus constants
  file_store.py          # FileStore ABC
  sqlite_repo.py         # SQLiteTaskRepository (dev/test backend)
  local_store.py         # LocalFileStore (dev/test backend)
tests/
  conftest.py            # Isolated fixture: temp SQLite + temp ZIP dir, monkeypatches lifespan
  test_tasks.py          # 36 tests covering all endpoints and state transitions
```

---

## Data Models

### Task (iwsc_tasks table)

```
ant_id           TEXT PK       — unique task identifier, e.g. "IWSC-2026-001"
ant_period       TEXT          — task timestamp, UTC ISO8601, e.g. "2026-05-26T08:00:00Z"
external_context TEXT          — JSON string: {"lot_id", "eqp_id", "recipe"}
ant_active       INTEGER       — TaskStatus enum: 0=PENDING, 1=CLAIMED, 2=COMPLETE
created_at       TEXT          — UTC ISO8601
updated_at       TEXT          — UTC ISO8601
```

### Result (iwsc_results table)

```
id                INTEGER PK AUTOINCREMENT
ant_id            TEXT          — FK to iwsc_tasks.ant_id
platform_task_id  TEXT NULLABLE — CIM platform's internal task UUID
annotation_json   TEXT NULLABLE — JSON string of COCO annotation payload
new_classification TEXT NULLABLE — final label, e.g. "OK" / "NG"
annotated_by      TEXT NULLABLE — operator identifier
received_at       TEXT          — UTC ISO8601
```

### Public Task Shape (camelCase, returned by all public GET endpoints)

```python
{
    "antID":            str,
    "antActive":        int,          # TaskStatus value
    "antPeriod":        str,
    "external_context": dict,         # parsed from JSON string — always a dict, never a string
    "download_url":     str | None,   # only present on GET /tasks/{ant_id}
}
```

**Important:** `get_task()` returns raw snake_case `dict(row)` for internal router use.
Public HTTP responses always use the camelCase shape via `_task_public()` or `_row_to_task()`.

---

## TaskStatus Constants

```python
# storage/task_repo.py
class TaskStatus:
    PENDING  = 0
    CLAIMED  = 1
    COMPLETE = 2
```

Always use these constants — never hardcode 0/1/2 in new code.

---

## API Contract

### GET /health
Response: `{"status": "ok", "service": "iWISC"}`

---

### GET /tasks
Returns all tasks with `ant_active = TaskStatus.PENDING`.
Response: `list[PublicTask]` (without `download_url` field).

### GET /getAntList
Alias for `GET /tasks`. Exists for CIM RestConnector compatibility.

---

### GET /tasks/{ant_id}
Returns a single task by ID including `download_url`.
- 200: `PublicTask` with `download_url: str | None`
- 404: task not found

---

### POST /getAntTaskDetail
CIM compat endpoint. Returns ZIP download URL.
Request body: `{"antID": str, "format": str | None}`
- 200: `{"antID": str, "download_url": str | None}`
- 404: task not found

---

### GET /files/{filename}
Serves ZIP files from `test_zips/` directory (LocalFileStore only).
Path traversal is blocked: resolves path and calls `relative_to(zips_dir)`.
- 200: `application/zip` binary
- 404: file not found or outside zips_dir or non-.zip extension

For MinIO backend, `get_local_path()` returns `None` → this endpoint returns 404.
Clients should use the presigned URL from `download_url` directly.

---

### PATCH /tasks/{ant_id}/claim
Atomically transitions task from PENDING → CLAIMED using conditional UPDATE.
- 200: `{"status": "ok", "ant_id": str}`
- 404: task not found
- 409: task not in PENDING state (already claimed or complete)

**Implementation note:** `claim_task()` in the repo layer uses:
`UPDATE ... WHERE ant_id = ? AND ant_active = TaskStatus.PENDING`
Returns `bool` (True = claimed, False = race lost). The router checks the bool.
Do NOT use read-then-write pattern — it has a TOCTOU race.

---

### POST /tasks/{ant_id}/result
Submits annotation result. Transitions task CLAIMED → COMPLETE.
Inserts into `iwsc_results` and updates `iwsc_tasks.ant_active` in one transaction.

Request body:
```python
{
    "platform_task_id":   str | None,
    "annotation_json":    Any | None,   # serialized to JSON string before storage
    "new_classification": str | None,
    "new_classification": str | None,
    "annotated_by":       str | None,
}
```

- 200: `{"status": "ok", "ant_id": str, "received_at": str}`
- 404: task not found
- 409: task is not in CLAIMED state (`ant_active != TaskStatus.CLAIMED`)

**State guard:** Only `ant_active == 1 (CLAIMED)` is accepted. Submitting on
PENDING (0) or COMPLETE (2) returns 409. This is enforced in the router, not the repo.

---

### GET /tasks/{ant_id}/result
Returns all stored results for a task, ordered by `received_at DESC`.
Response: `list[Result]` where `annotation_json` is **parsed back to dict** (not a string).
- 200: list (empty if no results submitted yet)
- 404: task not found

---

### GET /admin/tasks
Returns all tasks regardless of `ant_active`. Same camelCase shape as public tasks.

### POST /admin/reset
Resets all tasks to `ant_active = TaskStatus.PENDING` AND deletes all rows in `iwsc_results`.
Response: `{"status": "ok", "reset_count": int}`

---

## State Machine Rules

```
PENDING (0) ──[PATCH /claim, atomic UPDATE WHERE ant_active=0]──▶ CLAIMED (1)
CLAIMED (1) ──[POST /result]──────────────────────────────────▶ COMPLETE (2)
ANY STATE   ──[POST /admin/reset]──────────────────────────────▶ PENDING (0)
```

Illegal transitions that return 409:
- PATCH /claim when ant_active != 0
- POST /result when ant_active != 1

---

## Abstract Interfaces

### TaskRepository (storage/task_repo.py)

```python
class TaskRepository(ABC):
    def init(self) -> None: ...
        # Create tables/schema if needed. May be no-op for Oracle (DBA pre-creates).

    def seed_if_empty(self, now: str) -> int: ...
        # Insert default tasks if table empty. Returns count inserted (0 = skipped).

    def get_pending_tasks(self) -> list[dict]: ...
        # Returns camelCase task dicts, ant_active = PENDING only, ordered by ant_period.

    def get_task(self, ant_id: str) -> dict | None: ...
        # Returns raw snake_case dict(row) for internal router use. None if not found.

    def claim_task(self, ant_id: str, now: str) -> bool: ...
        # Atomic conditional UPDATE. True = claimed, False = already taken.

    def submit_result(self, ant_id: str, *, platform_task_id, annotation_json,
                      new_classification, annotated_by, now: str) -> None: ...
        # Inserts result + updates ant_active to COMPLETE. Must be atomic (one transaction).

    def get_results(self, ant_id: str) -> list[dict]: ...
        # Returns result dicts, annotation_json parsed to dict (not string).

    def list_all_tasks(self) -> list[dict]: ...
        # Returns camelCase task dicts, all ant_active values, ordered by ant_period.

    def reset_all(self, now: str) -> int: ...
        # DELETE FROM iwsc_results; UPDATE ant_active=PENDING. Returns task count.
```

### FileStore (storage/file_store.py)

```python
class FileStore(ABC):
    def get_download_url(self, ant_id: str) -> str | None: ...
        # LocalFileStore: returns http://BASE_URL/files/{ant_id}.zip if file exists, else None.
        # MinIOFileStore: returns presigned GET URL if object exists, else None.

    def get_local_path(self, filename: str) -> Path | None: ...
        # Non-abstract. LocalFileStore overrides this to return a filesystem Path for FileResponse.
        # MinIOFileStore leaves it as None (base class default).
        # Router's GET /files/{filename} returns 404 when this is None.
```

---

## Dependency Injection Pattern

```python
# deps.py — module-level singletons, set once at startup
def configure(task_repo: TaskRepository, file_store: FileStore) -> None: ...
def get_task_repo() -> TaskRepository: ...   # raises RuntimeError if not configured
def get_file_store() -> FileStore: ...       # raises RuntimeError if not configured

# Router usage
@router.get("/tasks")
def list_tasks(repo: TaskRepository = Depends(deps.get_task_repo)):
    ...

# Test override (FastAPI dependency_overrides take precedence over Depends)
app.dependency_overrides[deps.get_task_repo] = lambda: my_test_repo
app.dependency_overrides[deps.get_file_store] = lambda: my_test_store
```

---

## Implementing a New Backend

### Oracle (TaskRepository)

Key differences from SQLite:
- Use `python-oracledb` (thick or thin mode)
- Placeholders: `:1 :2 :3` or `:name` (NOT `?`)
- `conn.cursor()` context manager, explicit `cursor.execute()`
- `cursor.rowcount` works the same for UPDATE
- Use a connection pool (`oracledb.create_pool`)
- `init()` is typically a no-op; tables created by DBA DDL scripts
- `external_context` stored as VARCHAR2(4000) or CLOB; JSON serialization same as SQLite

Minimal stub:
```python
import json, oracledb
from .task_repo import TaskRepository, TaskStatus

class OracleTaskRepository(TaskRepository):
    def __init__(self, user: str, password: str, dsn: str):
        self._pool = oracledb.create_pool(user=user, password=password, dsn=dsn, min=2, max=10)

    def init(self) -> None:
        pass  # DBA pre-creates tables

    def seed_if_empty(self, now: str) -> int:
        with self._pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM iwsc_tasks")
                if cur.fetchone()[0] > 0:
                    return 0
                for task in _SEED_TASKS:
                    cur.execute(
                        "INSERT INTO iwsc_tasks VALUES (:1,:2,:3,:4,:5,:6)",
                        (task["ant_id"], task["ant_period"],
                         json.dumps(task["external_context"]),
                         TaskStatus.PENDING, now, now)
                    )
                conn.commit()
                return len(_SEED_TASKS)

    def claim_task(self, ant_id: str, now: str) -> bool:
        with self._pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE iwsc_tasks SET ant_active=:1, updated_at=:2 "
                    "WHERE ant_id=:3 AND ant_active=:4",
                    (TaskStatus.CLAIMED, now, ant_id, TaskStatus.PENDING)
                )
                conn.commit()
                return cur.rowcount == 1

    # Implement remaining methods following the same pattern.
    # All SQL is standard; adapt placeholder syntax only.
```

### MinIO (FileStore)

```python
from datetime import timedelta
from minio import Minio
from minio.error import S3Error
from .file_store import FileStore

class MinIOFileStore(FileStore):
    def __init__(self, endpoint: str, access_key: str, secret_key: str,
                 bucket: str, presign_expires_sec: int = 3600, secure: bool = True):
        self._client = Minio(endpoint, access_key=access_key,
                             secret_key=secret_key, secure=secure)
        self._bucket = bucket
        self._expires = timedelta(seconds=presign_expires_sec)

    def get_download_url(self, ant_id: str) -> str | None:
        try:
            self._client.stat_object(self._bucket, f"{ant_id}.zip")
            return self._client.presigned_get_object(
                self._bucket, f"{ant_id}.zip", expires=self._expires
            )
        except S3Error:
            return None

    # get_local_path() returns None (base class default) — correct for MinIO.
    # GET /files/{filename} will return 404; clients must use presigned URL directly.
```

### Wiring in main.py

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    repo = OracleTaskRepository(
        user=os.environ["ORACLE_USER"],
        password=os.environ["ORACLE_PASSWORD"],
        dsn=os.environ["ORACLE_DSN"],
    )
    store = MinIOFileStore(
        endpoint=os.environ["MINIO_ENDPOINT"],
        access_key=os.environ["MINIO_ACCESS_KEY"],
        secret_key=os.environ["MINIO_SECRET_KEY"],
        bucket=os.environ["MINIO_BUCKET"],
    )
    repo.init()
    repo.seed_if_empty(now)
    deps.configure(repo, store)
    yield
```

No changes to routers, tests, or any other file.

---

## ZIP Package Format

```
{ant_id}.zip
├── images/
│   └── *.png               # any image files
└── annotations.json        # COCO format
```

Minimal valid `annotations.json`:
```json
{
  "images": [{"id": 1, "file_name": "img.png", "width": 64, "height": 64}],
  "annotations": [{"id": 1, "image_id": 1, "category_id": 1,
                   "bbox": [0,0,10,10], "area": 100, "iscrowd": 0}],
  "categories": [{"id": 1, "name": "defect_type"}]
}
```

---

## Environment Variables

| Variable         | Default                    | Description                              |
|------------------|----------------------------|------------------------------------------|
| `IWSC_BASE_URL`  | `http://localhost:8765`    | Base URL embedded in `download_url` responses |
| `ORACLE_USER`    | —                          | Oracle DB username (production only)     |
| `ORACLE_PASSWORD`| —                          | Oracle DB password (production only)     |
| `ORACLE_DSN`     | —                          | Oracle DSN string, e.g. `host:1521/SVC`  |
| `MINIO_ENDPOINT` | —                          | MinIO host:port, e.g. `minio.host:9000`  |
| `MINIO_ACCESS_KEY`| —                         | MinIO access key (production only)       |
| `MINIO_SECRET_KEY`| —                         | MinIO secret key (production only)       |
| `MINIO_BUCKET`   | —                          | Bucket name containing task ZIPs         |

---

## Test Isolation Pattern

```python
# conftest.py pattern for any new test file
@pytest.fixture()
def client(tmp_path, monkeypatch):
    repo = SQLiteTaskRepository(db_path=str(tmp_path / "test.db"))
    store = LocalFileStore(tmp_path / "zips", "http://testserver")
    repo.init()
    repo.seed_if_empty(now)

    monkeypatch.setattr(deps, "configure", lambda r, s: None)  # prevent lifespan override
    app.dependency_overrides[deps.get_task_repo] = lambda: repo
    app.dependency_overrides[deps.get_file_store] = lambda: store

    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
```

`SQLiteTaskRepository` accepts `db_path=":memory:"` for fully in-memory tests.

---

## Key Invariants (do not violate)

1. `claim_task` MUST use a single atomic `UPDATE ... WHERE ant_active = PENDING`.
   Never read-then-write — this has a TOCTOU race under concurrent clients.

2. `submit_result` MUST insert into `iwsc_results` AND update `iwsc_tasks.ant_active`
   in one transaction. Partial writes leave the DB in an inconsistent state.

3. `reset_all` MUST delete from `iwsc_results` before resetting `ant_active`.
   Stale results after a reset cause false positives in integration tests.

4. `get_local_path` MUST call `resolved.relative_to(zips_dir.resolve())` and return
   `None` on `ValueError`. Skipping this allows path traversal to arbitrary files.

5. All public HTTP responses for tasks MUST return `external_context` as a parsed dict,
   never as a JSON string. `_row_to_task` and `_task_public` enforce this.

6. `deps.get_task_repo()` and `deps.get_file_store()` raise `RuntimeError` if called
   before `deps.configure()`. This surfaces misconfiguration as a clear error, not
   a silent `AttributeError` on `None`.
