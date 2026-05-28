"""
Full integration test suite for the iWISC AOI simulator service.

Each test uses an isolated in-memory SQLite database and temp ZIP directory
(see conftest.py). Tests cover happy paths, error cases, and the full
claim → result flow.
"""

import pytest
from fastapi.testclient import TestClient

from storage.task_repo import TaskStatus
from tests.conftest import SEED_IDS, TASK_WITH_ZIP, TASK_WITHOUT_ZIP

# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

def test_health(client: TestClient):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "iWISC"}


# ---------------------------------------------------------------------------
# GET /tasks  &  GET /getAntList
# ---------------------------------------------------------------------------

def test_list_pending_tasks_returns_all_seeds(client: TestClient):
    r = client.get("/tasks")
    assert r.status_code == 200
    tasks = r.json()
    assert len(tasks) == len(SEED_IDS)
    ids = {t["antID"] for t in tasks}
    assert ids == set(SEED_IDS)


def test_list_pending_tasks_shape(client: TestClient):
    task = client.get("/tasks").json()[0]
    assert set(task.keys()) == {"antID", "antActive", "antPeriod", "external_context"}
    assert task["antActive"] == TaskStatus.PENDING
    assert isinstance(task["external_context"], dict)


def test_get_ant_list_matches_tasks(client: TestClient):
    assert client.get("/getAntList").json() == client.get("/tasks").json()


def test_claimed_task_not_in_pending(client: TestClient):
    client.patch(f"/tasks/{SEED_IDS[0]}/claim")
    pending_ids = {t["antID"] for t in client.get("/tasks").json()}
    assert SEED_IDS[0] not in pending_ids


# ---------------------------------------------------------------------------
# POST /getAntTaskDetail
# ---------------------------------------------------------------------------

def test_get_task_detail_with_zip(client: TestClient):
    r = client.post("/getAntTaskDetail", json={"antID": TASK_WITH_ZIP})
    assert r.status_code == 200
    body = r.json()
    assert body["antID"] == TASK_WITH_ZIP
    assert body["download_url"] is not None
    assert TASK_WITH_ZIP in body["download_url"]


def test_get_task_detail_without_zip(client: TestClient):
    r = client.post("/getAntTaskDetail", json={"antID": TASK_WITHOUT_ZIP})
    assert r.status_code == 200
    assert r.json()["download_url"] is None


def test_get_task_detail_not_found(client: TestClient):
    r = client.post("/getAntTaskDetail", json={"antID": "DOES-NOT-EXIST"})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# GET /files/{filename}
# ---------------------------------------------------------------------------

def test_serve_file_ok(client: TestClient):
    r = client.get(f"/files/{TASK_WITH_ZIP}.zip")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"


def test_serve_file_not_found(client: TestClient):
    r = client.get("/files/nonexistent.zip")
    assert r.status_code == 404


def test_serve_file_path_traversal_blocked(client: TestClient):
    r = client.get("/files/../main.py")
    assert r.status_code == 404


def test_serve_file_non_zip_blocked(client: TestClient):
    r = client.get("/files/somefile.txt")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# PATCH /tasks/{ant_id}/claim
# ---------------------------------------------------------------------------

def test_claim_task_ok(client: TestClient):
    ant_id = SEED_IDS[0]
    r = client.patch(f"/tasks/{ant_id}/claim")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "ant_id": ant_id}


def test_claim_task_changes_state(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    all_tasks = {t["antID"]: t for t in client.get("/admin/tasks").json()}
    assert all_tasks[ant_id]["antActive"] == TaskStatus.CLAIMED


def test_claim_task_not_found(client: TestClient):
    r = client.patch("/tasks/DOES-NOT-EXIST/claim")
    assert r.status_code == 404


def test_claim_task_already_claimed_returns_409(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    r = client.patch(f"/tasks/{ant_id}/claim")
    assert r.status_code == 409


def test_claim_completed_task_returns_409(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    client.post(f"/tasks/{ant_id}/result", json={"new_classification": "OK"})
    r = client.patch(f"/tasks/{ant_id}/claim")
    assert r.status_code == 409


# ---------------------------------------------------------------------------
# POST /tasks/{ant_id}/result
# ---------------------------------------------------------------------------

def test_submit_result_ok(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    r = client.post(f"/tasks/{ant_id}/result", json={
        "platform_task_id": "PT-001",
        "new_classification": "NG",
        "annotated_by": "tester",
        "annotation_json": {"labels": ["scratch"]},
    })
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["ant_id"] == ant_id
    assert "received_at" in body


def test_submit_result_marks_task_completed(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    client.post(f"/tasks/{ant_id}/result", json={"new_classification": "OK"})
    all_tasks = {t["antID"]: t for t in client.get("/admin/tasks").json()}
    assert all_tasks[ant_id]["antActive"] == TaskStatus.COMPLETE


def test_submit_result_on_unclaimed_task_returns_409(client: TestClient):
    r = client.post(f"/tasks/{SEED_IDS[0]}/result", json={"new_classification": "OK"})
    assert r.status_code == 409


def test_submit_result_on_completed_task_returns_409(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    client.post(f"/tasks/{ant_id}/result", json={"new_classification": "OK"})
    r = client.post(f"/tasks/{ant_id}/result", json={"new_classification": "OK"})
    assert r.status_code == 409


def test_submit_result_not_found(client: TestClient):
    r = client.post("/tasks/DOES-NOT-EXIST/result", json={"new_classification": "OK"})
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# GET /tasks/{ant_id}/result
# ---------------------------------------------------------------------------

def test_get_result_empty_before_submit(client: TestClient):
    r = client.get(f"/tasks/{SEED_IDS[0]}/result")
    assert r.status_code == 200
    assert r.json() == []


def test_get_result_after_submit(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    client.post(f"/tasks/{ant_id}/result", json={
        "platform_task_id": "PT-XYZ",
        "new_classification": "NG",
        "annotated_by": "tester",
        "annotation_json": {"labels": ["crack"]},
    })
    results = client.get(f"/tasks/{ant_id}/result").json()
    assert len(results) == 1
    r = results[0]
    assert r["ant_id"] == ant_id
    assert r["new_classification"] == "NG"
    assert r["annotated_by"] == "tester"
    assert r["platform_task_id"] == "PT-XYZ"
    assert isinstance(r["annotation_json"], dict)
    assert r["annotation_json"] == {"labels": ["crack"]}


def test_get_result_not_found(client: TestClient):
    r = client.get("/tasks/DOES-NOT-EXIST/result")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# GET /tasks/{ant_id} — single task detail
# ---------------------------------------------------------------------------

def test_get_single_task_ok(client: TestClient):
    r = client.get(f"/tasks/{SEED_IDS[0]}")
    assert r.status_code == 200
    body = r.json()
    assert body["antID"] == SEED_IDS[0]
    assert body["antActive"] == TaskStatus.PENDING
    assert isinstance(body["external_context"], dict)
    assert "download_url" in body


def test_get_single_task_with_zip_has_url(client: TestClient):
    r = client.get(f"/tasks/{TASK_WITH_ZIP}")
    assert r.status_code == 200
    assert r.json()["download_url"] is not None


def test_get_single_task_without_zip_url_is_none(client: TestClient):
    r = client.get(f"/tasks/{TASK_WITHOUT_ZIP}")
    assert r.status_code == 200
    assert r.json()["download_url"] is None


def test_get_single_task_reflects_state_change(client: TestClient):
    ant_id = SEED_IDS[0]
    assert client.get(f"/tasks/{ant_id}").json()["antActive"] == TaskStatus.PENDING
    client.patch(f"/tasks/{ant_id}/claim")
    assert client.get(f"/tasks/{ant_id}").json()["antActive"] == TaskStatus.CLAIMED


def test_get_single_task_not_found(client: TestClient):
    r = client.get("/tasks/DOES-NOT-EXIST")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# GET /admin/tasks
# ---------------------------------------------------------------------------

def test_admin_list_tasks_returns_all(client: TestClient):
    tasks = client.get("/admin/tasks").json()
    assert len(tasks) == len(SEED_IDS)


def test_admin_list_tasks_camel_case_keys(client: TestClient):
    task = client.get("/admin/tasks").json()[0]
    assert "antID" in task
    assert "antActive" in task
    assert isinstance(task["external_context"], dict)


def test_admin_list_tasks_includes_all_states(client: TestClient):
    client.patch(f"/tasks/{SEED_IDS[0]}/claim")
    client.patch(f"/tasks/{SEED_IDS[1]}/claim")
    client.post(f"/tasks/{SEED_IDS[1]}/result", json={"new_classification": "OK"})
    tasks = {t["antID"]: t for t in client.get("/admin/tasks").json()}
    assert tasks[SEED_IDS[0]]["antActive"] == TaskStatus.CLAIMED
    assert tasks[SEED_IDS[1]]["antActive"] == TaskStatus.COMPLETE
    assert tasks[SEED_IDS[2]]["antActive"] == TaskStatus.PENDING


# ---------------------------------------------------------------------------
# POST /admin/reset
# ---------------------------------------------------------------------------

def test_admin_reset_reverts_all_to_pending(client: TestClient):
    for ant_id in SEED_IDS[:3]:
        client.patch(f"/tasks/{ant_id}/claim")
    r = client.post("/admin/reset")
    assert r.status_code == 200
    assert r.json()["reset_count"] == len(SEED_IDS)
    tasks = client.get("/tasks").json()
    assert len(tasks) == len(SEED_IDS)


def test_admin_reset_clears_results(client: TestClient):
    ant_id = SEED_IDS[0]
    client.patch(f"/tasks/{ant_id}/claim")
    client.post(f"/tasks/{ant_id}/result", json={"new_classification": "OK"})
    assert len(client.get(f"/tasks/{ant_id}/result").json()) == 1
    client.post("/admin/reset")
    assert client.get(f"/tasks/{ant_id}/result").json() == []


# ---------------------------------------------------------------------------
# Full integration flow
# ---------------------------------------------------------------------------

def test_full_flow(client: TestClient):
    ant_id = TASK_WITH_ZIP

    # 1. task is pending
    pending = {t["antID"] for t in client.get("/tasks").json()}
    assert ant_id in pending

    # 2. get task detail → has ZIP URL
    detail = client.post("/getAntTaskDetail", json={"antID": ant_id}).json()
    assert detail["download_url"] is not None

    # 3. claim
    assert client.patch(f"/tasks/{ant_id}/claim").status_code == 200

    # 4. no longer in pending list
    pending_after = {t["antID"] for t in client.get("/tasks").json()}
    assert ant_id not in pending_after

    # 5. submit result
    r = client.post(f"/tasks/{ant_id}/result", json={
        "platform_task_id": "PT-FULL-001",
        "new_classification": "NG",
        "annotated_by": "ci-bot",
        "annotation_json": {"defects": 2},
    })
    assert r.status_code == 200

    # 6. result persisted with correct shape
    results = client.get(f"/tasks/{ant_id}/result").json()
    assert len(results) == 1
    assert results[0]["new_classification"] == "NG"
    assert results[0]["annotation_json"] == {"defects": 2}

    # 7. reset → task is pending again, result cleared
    client.post("/admin/reset")
    assert ant_id in {t["antID"] for t in client.get("/tasks").json()}
    assert client.get(f"/tasks/{ant_id}/result").json() == []
