import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .task_repo import TaskRepository, TaskStatus

_DB_PATH = Path(__file__).resolve().parents[1] / "iwsc.db"

_SEED_TASKS = [
    {"ant_id": "IWSC-2026-001", "ant_period": "2026-05-26T08:00:00Z", "external_context": {"lot_id": "L001", "eqp_id": "AOI-A3", "recipe": "DRAM_256G"}},
    {"ant_id": "IWSC-2026-002", "ant_period": "2026-05-27T08:00:00Z", "external_context": {"lot_id": "L002", "eqp_id": "AOI-B1", "recipe": "NAND_512G"}},
    {"ant_id": "IWSC-2026-003", "ant_period": "2026-05-28T08:00:00Z", "external_context": {"lot_id": "L003", "eqp_id": "AOI-A3", "recipe": "DRAM_256G"}},
    {"ant_id": "IWSC-2026-004", "ant_period": "2026-05-29T08:00:00Z", "external_context": {"lot_id": "L004", "eqp_id": "AOI-B1", "recipe": "NAND_512G"}},
    {"ant_id": "IWSC-2026-005", "ant_period": "2026-05-30T08:00:00Z", "external_context": {"lot_id": "L005", "eqp_id": "AOI-A3", "recipe": "DRAM_256G"}},
]


class SQLiteTaskRepository(TaskRepository):

    def __init__(self, db_path: str | Path = _DB_PATH):
        self._db_path = str(db_path)

    @contextmanager
    def _db(self):
        """Open a connection, yield it, roll back and raise RuntimeError on sqlite3.Error."""
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        except sqlite3.Error as e:
            conn.rollback()
            raise RuntimeError(f"Database error: {e}") from e
        finally:
            conn.close()

    def init(self) -> None:
        with self._db() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS iwsc_tasks (
                    ant_id          TEXT PRIMARY KEY,
                    ant_period      TEXT,
                    external_context TEXT,
                    ant_active      INTEGER DEFAULT 0,
                    created_at      TEXT,
                    updated_at      TEXT
                );
                CREATE TABLE IF NOT EXISTS iwsc_results (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    ant_id          TEXT NOT NULL,
                    platform_task_id TEXT,
                    annotation_json TEXT,
                    new_classification TEXT,
                    annotated_by    TEXT,
                    received_at     TEXT
                );
            """)

    def seed_if_empty(self, now: str) -> int:
        """Insert seed tasks if table is empty. Returns number of tasks inserted (0 if skipped)."""
        with self._db() as conn:
            if conn.execute("SELECT COUNT(*) FROM iwsc_tasks").fetchone()[0] > 0:
                return 0
            for task in _SEED_TASKS:
                conn.execute(
                    "INSERT INTO iwsc_tasks (ant_id, ant_period, external_context, ant_active, created_at, updated_at) VALUES (?, ?, ?, 0, ?, ?)",
                    (task["ant_id"], task["ant_period"], json.dumps(task["external_context"]), now, now),
                )
            conn.commit()
            return len(_SEED_TASKS)

    @staticmethod
    def _row_to_task(row) -> dict:
        return {
            "antID": row["ant_id"],
            "antActive": row["ant_active"],
            "antPeriod": row["ant_period"],
            "external_context": json.loads(row["external_context"]) if row["external_context"] else {},
        }

    @staticmethod
    def _row_to_result(row) -> dict:
        return {
            "id": row["id"],
            "ant_id": row["ant_id"],
            "platform_task_id": row["platform_task_id"],
            "annotation_json": json.loads(row["annotation_json"]) if row["annotation_json"] else None,
            "new_classification": row["new_classification"],
            "annotated_by": row["annotated_by"],
            "received_at": row["received_at"],
        }

    def get_pending_tasks(self) -> list[dict]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM iwsc_tasks WHERE ant_active = ? ORDER BY ant_period",
                (TaskStatus.PENDING,),
            ).fetchall()
            return [self._row_to_task(r) for r in rows]

    def get_task(self, ant_id: str) -> dict | None:
        with self._db() as conn:
            row = conn.execute("SELECT * FROM iwsc_tasks WHERE ant_id = ?", (ant_id,)).fetchone()
            return dict(row) if row else None

    def claim_task(self, ant_id: str, now: str) -> bool:
        with self._db() as conn:
            result = conn.execute(
                "UPDATE iwsc_tasks SET ant_active = ?, updated_at = ? WHERE ant_id = ? AND ant_active = ?",
                (TaskStatus.CLAIMED, now, ant_id, TaskStatus.PENDING),
            )
            conn.commit()
            return result.rowcount == 1

    def submit_result(
        self,
        ant_id: str,
        *,
        platform_task_id: str | None,
        annotation_json: str | None,
        new_classification: str | None,
        annotated_by: str | None,
        now: str,
    ) -> None:
        with self._db() as conn:
            conn.execute(
                "INSERT INTO iwsc_results (ant_id, platform_task_id, annotation_json, new_classification, annotated_by, received_at) VALUES (?, ?, ?, ?, ?, ?)",
                (ant_id, platform_task_id, annotation_json, new_classification, annotated_by, now),
            )
            conn.execute(
                "UPDATE iwsc_tasks SET ant_active = ?, updated_at = ? WHERE ant_id = ?",
                (TaskStatus.COMPLETE, now, ant_id),
            )
            conn.commit()

    def get_results(self, ant_id: str) -> list[dict]:
        with self._db() as conn:
            rows = conn.execute(
                "SELECT * FROM iwsc_results WHERE ant_id = ? ORDER BY received_at DESC",
                (ant_id,),
            ).fetchall()
            return [self._row_to_result(r) for r in rows]

    def list_all_tasks(self) -> list[dict]:
        with self._db() as conn:
            rows = conn.execute("SELECT * FROM iwsc_tasks ORDER BY ant_period").fetchall()
            return [self._row_to_task(r) for r in rows]

    def reset_all(self, now: str) -> int:
        with self._db() as conn:
            conn.execute("DELETE FROM iwsc_results")
            result = conn.execute(
                "UPDATE iwsc_tasks SET ant_active = ?, updated_at = ?",
                (TaskStatus.PENDING, now),
            )
            conn.commit()
            return result.rowcount
