import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

import deps
from storage.task_repo import TaskRepository, TaskStatus
from storage.file_store import FileStore

router = APIRouter()
logger = logging.getLogger(__name__)


class ResultPayload(BaseModel):
    platform_task_id: str | None = None
    annotation_json: Any = None
    new_classification: str | None = None
    annotated_by: str | None = None


class AntTaskDetailRequest(BaseModel):
    antID: str
    format: str | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _task_public(raw: dict, download_url: str | None = None) -> dict:
    """Convert raw snake_case DB row to the public camelCase task shape."""
    return {
        "antID": raw["ant_id"],
        "antActive": raw["ant_active"],
        "antPeriod": raw["ant_period"],
        "external_context": json.loads(raw["external_context"]) if raw["external_context"] else {},
        "download_url": download_url,
    }


# ---------------------------------------------------------------------------
# GET /tasks — return all pending tasks (ant_active = 0)
# ---------------------------------------------------------------------------

@router.get("/tasks", summary="Get pending tasks (ant_active=0)")
def list_pending_tasks(repo: TaskRepository = Depends(deps.get_task_repo)):
    tasks = repo.get_pending_tasks()
    logger.debug("Pending tasks polled: %d task(s) available", len(tasks))
    return tasks


@router.get("/getAntList", summary="CIM platform compat alias for GET /tasks")
def get_ant_list(repo: TaskRepository = Depends(deps.get_task_repo)):
    return repo.get_pending_tasks()


# ---------------------------------------------------------------------------
# GET /tasks/{ant_id} — get single task detail including download_url
# ---------------------------------------------------------------------------

@router.get("/tasks/{ant_id}", summary="Get a single task by ID (includes download_url)")
def get_single_task(
    ant_id: str,
    repo: TaskRepository = Depends(deps.get_task_repo),
    store: FileStore = Depends(deps.get_file_store),
):
    raw = repo.get_task(ant_id)
    if raw is None:
        logger.warning("Task not found: %r", ant_id)
        raise HTTPException(status_code=404, detail=f"Task {ant_id!r} not found")
    return _task_public(raw, download_url=store.get_download_url(ant_id))


# ---------------------------------------------------------------------------
# POST /getAntTaskDetail — CIM platform compat: return task ZIP download URL
# ---------------------------------------------------------------------------

@router.get("/files/{filename}", summary="Serve test ZIP files")
def serve_file(filename: str, store: FileStore = Depends(deps.get_file_store)):
    path = store.get_local_path(filename)
    if path is None:
        logger.warning("File not found or path traversal attempt: %r", filename)
        raise HTTPException(status_code=404, detail=f"{filename!r} not found")
    logger.info("Serving file: %s", filename)
    return FileResponse(path, media_type="application/zip", filename=filename)


@router.post("/getAntTaskDetail", summary="Return task detail (ZIP URL) for a given antID")
def get_ant_task_detail(
    body: AntTaskDetailRequest,
    repo: TaskRepository = Depends(deps.get_task_repo),
    store: FileStore = Depends(deps.get_file_store),
):
    if repo.get_task(body.antID) is None:
        logger.warning("getAntTaskDetail: task %r not found", body.antID)
        raise HTTPException(status_code=404, detail=f"Task {body.antID!r} not found")
    download_url = store.get_download_url(body.antID)
    logger.info("Task detail requested: ant_id=%s download_url=%s", body.antID, download_url)
    return {"antID": body.antID, "download_url": download_url}


# ---------------------------------------------------------------------------
# PATCH /tasks/{ant_id}/claim — mark task as claimed (ant_active=1)
# ---------------------------------------------------------------------------

@router.patch("/tasks/{ant_id}/claim", summary="Mark task as claimed (ant_active=1)")
def claim_task(ant_id: str, repo: TaskRepository = Depends(deps.get_task_repo)):
    task = repo.get_task(ant_id)
    if task is None:
        logger.warning("Claim failed: task %r not found", ant_id)
        raise HTTPException(status_code=404, detail=f"Task {ant_id!r} not found")
    claimed = repo.claim_task(ant_id, _utc_now())
    if not claimed:
        task = repo.get_task(ant_id)
        logger.warning(
            "Claim rejected: task %r already claimed or completed (ant_active=%s)",
            ant_id, task["ant_active"],
        )
        raise HTTPException(
            status_code=409,
            detail=f"Task {ant_id!r} is already claimed or completed (ant_active={task['ant_active']})",
        )
    logger.info("Task claimed: ant_id=%s", ant_id)
    return {"status": "ok", "ant_id": ant_id}


# ---------------------------------------------------------------------------
# POST /tasks/{ant_id}/result — receive annotation result from platform
# ---------------------------------------------------------------------------

@router.post("/tasks/{ant_id}/result", summary="Receive annotation result from platform")
def submit_result(ant_id: str, payload: ResultPayload, repo: TaskRepository = Depends(deps.get_task_repo)):
    task = repo.get_task(ant_id)
    if task is None:
        logger.warning("Result submission failed: task %r not found", ant_id)
        raise HTTPException(status_code=404, detail=f"Task {ant_id!r} not found")
    if task["ant_active"] != TaskStatus.CLAIMED:
        logger.warning(
            "Result submission rejected: task %r not in claimed state (ant_active=%s)",
            ant_id, task["ant_active"],
        )
        raise HTTPException(
            status_code=409,
            detail=f"Task {ant_id!r} must be claimed before submitting a result (current ant_active={task['ant_active']})",
        )
    now = _utc_now()
    repo.submit_result(
        ant_id,
        platform_task_id=payload.platform_task_id,
        annotation_json=json.dumps(payload.annotation_json) if payload.annotation_json is not None else None,
        new_classification=payload.new_classification,
        annotated_by=payload.annotated_by,
        now=now,
    )
    logger.info(
        "Result received: ant_id=%s platform_task_id=%s classification=%s annotated_by=%s",
        ant_id, payload.platform_task_id, payload.new_classification, payload.annotated_by,
    )
    return {"status": "ok", "ant_id": ant_id, "received_at": now}


# ---------------------------------------------------------------------------
# GET /tasks/{ant_id}/result — retrieve stored result (debug)
# ---------------------------------------------------------------------------

@router.get("/tasks/{ant_id}/result", summary="Get stored result for a task (debug)")
def get_result(ant_id: str, repo: TaskRepository = Depends(deps.get_task_repo)):
    if repo.get_task(ant_id) is None:
        logger.warning("Get result failed: task %r not found", ant_id)
        raise HTTPException(status_code=404, detail=f"Task {ant_id!r} not found")
    return repo.get_results(ant_id)


# ---------------------------------------------------------------------------
# GET /admin/tasks — return ALL tasks regardless of ant_active (debug)
# ---------------------------------------------------------------------------

@router.get("/admin/tasks", summary="List all tasks with any status (admin/debug)")
def admin_list_tasks(repo: TaskRepository = Depends(deps.get_task_repo)):
    return repo.list_all_tasks()


# ---------------------------------------------------------------------------
# POST /admin/reset — reset all tasks and clear results for re-testing
# ---------------------------------------------------------------------------

@router.post("/admin/reset", summary="Reset all tasks to ant_active=0 and clear results (re-testing)")
def admin_reset(repo: TaskRepository = Depends(deps.get_task_repo)):
    count = repo.reset_all(_utc_now())
    logger.info("Admin reset: %d task(s) reverted to pending, all results cleared", count)
    return {"status": "ok", "reset_count": count}
