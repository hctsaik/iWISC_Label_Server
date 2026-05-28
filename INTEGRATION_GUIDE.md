# iWISC 模擬器整合指南

本指南適合以下兩種讀者：

- **CIM 平台整合者**：需要將標注平台對接 iWISC AOI 外部系統，想先用模擬器驗通協定
- **後端開發者**：完成驗證後，需要將模擬用的 SQLite / 本地檔案替換為正式的 Oracle DB 與 MinIO

---

## 一、系統角色說明

```
┌─────────────────────────────┐
│       CIM 標注平台           │   ← 你要對接的那一側
│  (module_022/023/024/025)   │
└────────────┬────────────────┘
             │ HTTP REST
             ▼
┌─────────────────────────────┐
│     iWISC AOI 外部系統       │   ← 本模擬器扮演的角色
│   (本模擬器 / 正式系統)       │
└─────────────────────────────┘
```

本模擬器讓你在沒有真實 iWISC 設備的情況下，完整驗證 CIM 平台的整合鏈路。
驗通後，只需替換 DB 與檔案儲存後端，即可接上正式環境。

---

## 二、啟動模擬器

### 前置需求

- Python 3.10 以上（`python --version` 確認）
- 建議使用虛擬環境

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 啟動

```bash
uvicorn main:app --port 8765 --reload
```

啟動後確認服務正常：

```bash
curl http://localhost:8765/health
# {"status":"ok","service":"iWISC"}
```

Swagger UI（互動式 API 文件）：http://localhost:8765/docs

---

## 三、完整通訊流程

### 流程圖

```
CIM Platform                          iWISC Simulator
     │                                       │
     │  ① 設定 server_host_name              │
     │     = http://localhost:8765            │
     │                                       │
     │──── GET /getAntList ─────────────────▶│
     │◀─── [{antID, antPeriod, ...}] ────────│
     │                                       │
     │──── PATCH /tasks/{ant_id}/claim ─────▶│
     │◀─── {status: "ok"} ───────────────────│
     │                                       │
     │──── POST /getAntTaskDetail ──────────▶│
     │     {antID: "IWSC-2026-001"}          │
     │◀─── {download_url: "http://..."} ─────│
     │                                       │
     │──── GET /files/{ant_id}.zip ─────────▶│
     │◀─── [ZIP 二進位檔案] ──────────────────│
     │                                       │
     │  (標注員在平台上完成標注)               │
     │                                       │
     │──── POST /tasks/{ant_id}/result ─────▶│
     │     {annotation_json, classification} │
     │◀─── {status: "ok", received_at} ──────│
```

### 任務狀態機

```
 ant_active = 0          ant_active = 1          ant_active = 2
 ┌─────────┐             ┌─────────┐             ┌─────────┐
 │ PENDING │──── claim ─▶│ CLAIMED │─── result ─▶│COMPLETE │
 └─────────┘             └─────────┘             └─────────┘
      ▲                                                │
      └──────────── POST /admin/reset ─────────────────┘
                    （重置整輪測試）
```

---

## 四、逐步驗證（curl 完整範例）

以下範例可以複製貼上直接執行。

### 步驟 1：查詢待標注任務

```bash
curl http://localhost:8765/getAntList
```

回應範例：
```json
[
  {
    "antID": "IWSC-2026-001",
    "antActive": 0,
    "antPeriod": "2026-05-26T08:00:00Z",
    "external_context": {
      "lot_id": "L001",
      "eqp_id": "AOI-A3",
      "recipe": "DRAM_256G"
    }
  }
]
```

### 步驟 2：查詢單一任務詳情（含下載 URL）

```bash
curl http://localhost:8765/tasks/IWSC-2026-001
```

回應範例：
```json
{
  "antID": "IWSC-2026-001",
  "antActive": 0,
  "antPeriod": "2026-05-26T08:00:00Z",
  "external_context": {"lot_id": "L001", "eqp_id": "AOI-A3", "recipe": "DRAM_256G"},
  "download_url": "http://localhost:8765/files/IWSC-2026-001.zip"
}
```

> `download_url` 為 `null` 表示此任務沒有測試 ZIP，可用來測試平台處理空標注的邏輯。

### 步驟 3：認領任務

```bash
curl -X PATCH http://localhost:8765/tasks/IWSC-2026-001/claim
```

回應：`{"status":"ok","ant_id":"IWSC-2026-001"}`

認領後任務不再出現在 `GET /tasks` 清單中。

### 步驟 4：取得 ZIP 下載 URL（CIM compat 路徑）

```bash
curl -X POST http://localhost:8765/getAntTaskDetail \
  -H "Content-Type: application/json" \
  -d '{"antID": "IWSC-2026-001"}'
```

回應：`{"antID":"IWSC-2026-001","download_url":"http://localhost:8765/files/IWSC-2026-001.zip"}`

### 步驟 5：下載 ZIP

```bash
curl -O http://localhost:8765/files/IWSC-2026-001.zip
```

ZIP 內部結構：
```
images/
  wafer_001.png
  wafer_002.png
annotations.json    ← COCO 格式標注
```

### 步驟 6：提交標注結果

```bash
curl -X POST http://localhost:8765/tasks/IWSC-2026-001/result \
  -H "Content-Type: application/json" \
  -d '{
    "platform_task_id": "PT-ABC-001",
    "new_classification": "NG",
    "annotated_by": "operator-01",
    "annotation_json": {
      "images": [{"id": 1, "file_name": "wafer_001.png"}],
      "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [10,10,50,50]}]
    }
  }'
```

回應：`{"status":"ok","ant_id":"IWSC-2026-001","received_at":"2026-05-29T00:00:00Z"}`

### 步驟 7：確認結果已儲存（debug）

```bash
curl http://localhost:8765/tasks/IWSC-2026-001/result
```

### 重置整輪測試

```bash
curl -X POST http://localhost:8765/admin/reset
# {"status":"ok","reset_count":5}
```

重置後所有任務回到 `ant_active=0`，`iwsc_results` 表也同步清空。

---

## 五、換接正式後端

驗通協定後，將模擬用的 SQLite 與本地檔案替換為正式環境的 Oracle DB 與 MinIO。

### 替換 DB：Oracle

新增 `storage/oracle_repo.py`，繼承 `TaskRepository`：

```python
import json
import oracledb  # pip install oracledb
from .task_repo import TaskRepository, TaskStatus

class OracleTaskRepository(TaskRepository):

    def __init__(self, user: str, password: str, dsn: str):
        self._pool = oracledb.create_pool(user=user, password=password, dsn=dsn, min=2, max=10)

    def init(self) -> None:
        # Oracle 資料表通常由 DBA 事先建立，這裡可以是 no-op
        # 如需自動建表，使用 CREATE TABLE ... (IF NOT EXISTS 在 Oracle 23c 才支援)
        pass

    def seed_if_empty(self, now: str) -> int:
        # Oracle 使用 :1 位置佔位符（或 :name 具名佔位符）
        with self._pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM iwsc_tasks")
                if cur.fetchone()[0] > 0:
                    return 0
                # ... 同 SQLite 邏輯，佔位符改為 :1 :2 ...
        return 0

    def get_pending_tasks(self) -> list[dict]:
        with self._pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT ant_id, ant_period, external_context, ant_active "
                    "FROM iwsc_tasks WHERE ant_active = :1 ORDER BY ant_period",
                    (TaskStatus.PENDING,)
                )
                return [self._row_to_task(r) for r in cur.fetchall()]

    def claim_task(self, ant_id: str, now: str) -> bool:
        with self._pool.acquire() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE iwsc_tasks SET ant_active = :1, updated_at = :2 "
                    "WHERE ant_id = :3 AND ant_active = :4",
                    (TaskStatus.CLAIMED, now, ant_id, TaskStatus.PENDING)
                )
                conn.commit()
                return cur.rowcount == 1

    # ... 其餘方法依同樣模式實作
```

### 替換檔案儲存：MinIO

新增 `storage/minio_store.py`，繼承 `FileStore`：

```python
from datetime import timedelta
from minio import Minio  # pip install minio
from minio.error import S3Error
from .file_store import FileStore

class MinIOFileStore(FileStore):

    def __init__(self, endpoint: str, access_key: str, secret_key: str,
                 bucket: str, presign_expires_sec: int = 3600, secure: bool = False):
        self._client = Minio(endpoint, access_key=access_key,
                             secret_key=secret_key, secure=secure)
        self._bucket = bucket
        self._expires = timedelta(seconds=presign_expires_sec)

    def get_download_url(self, ant_id: str) -> str | None:
        object_name = f"{ant_id}.zip"
        try:
            self._client.stat_object(self._bucket, object_name)
            return self._client.presigned_get_object(
                self._bucket, object_name, expires=self._expires
            )
        except S3Error:
            return None

    # get_local_path() 繼承基類的 None 預設值即可
    # /files/{filename} 端點對 MinIO store 會回傳 404，客端應直接使用 presigned URL
```

### 修改 main.py 接入正式後端

```python
# main.py — 替換這一段

import os
from storage.oracle_repo import OracleTaskRepository
from storage.minio_store import MinIOFileStore

@asynccontextmanager
async def lifespan(app: FastAPI):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    repo = OracleTaskRepository(
        user=os.environ["ORACLE_USER"],
        password=os.environ["ORACLE_PASSWORD"],
        dsn=os.environ["ORACLE_DSN"],          # e.g. "host:1521/XEPDB1"
    )
    store = MinIOFileStore(
        endpoint=os.environ["MINIO_ENDPOINT"],  # e.g. "minio.internal:9000"
        access_key=os.environ["MINIO_ACCESS_KEY"],
        secret_key=os.environ["MINIO_SECRET_KEY"],
        bucket=os.environ["MINIO_BUCKET"],
    )

    repo.init()
    repo.seed_if_empty(now)
    deps.configure(repo, store)
    yield
```

所有端點程式碼完全不需修改。

---

## 六、新增自訂測試資料

### 修改種子任務

編輯 `storage/sqlite_repo.py` 中的 `_SEED_TASKS`：

```python
_SEED_TASKS = [
    {
        "ant_id": "MY-TASK-001",
        "ant_period": "2026-06-01T08:00:00Z",
        "external_context": {
            "lot_id": "LOT-CUSTOM",
            "eqp_id": "AOI-X1",
            "recipe": "CUSTOM_RECIPE",
        },
    },
    # ...
]
```

刪除 `iwsc.db` 後重啟服務，新種子資料就會自動植入。

### 準備測試 ZIP

ZIP 需符合以下結構：

```
{ant_id}.zip
├── images/
│   ├── image_001.png
│   └── image_002.png
└── annotations.json    ← COCO 格式
```

`annotations.json` 最小格式：

```json
{
  "images": [
    {"id": 1, "file_name": "image_001.png", "width": 64, "height": 64}
  ],
  "annotations": [
    {
      "id": 1,
      "image_id": 1,
      "category_id": 1,
      "bbox": [10, 10, 30, 30],
      "area": 900,
      "iscrowd": 0
    }
  ],
  "categories": [
    {"id": 1, "name": "scratch"}
  ]
}
```

將 ZIP 放入 `test_zips/` 目錄，命名為 `{ant_id}.zip`，服務會自動偵測。

---

## 七、執行測試

```bash
pytest tests/ -v
```

36 個測試涵蓋所有端點、所有狀態轉移、path traversal 防護、以及完整整合流程。

---

## 八、常見問題

**Q：平台呼叫 `/getAntList` 卻拿到空陣列？**

執行 `curl http://localhost:8765/admin/tasks` 確認任務狀態。若 `antActive` 都是 `1` 或 `2`，表示任務已被認領或完成，執行 `POST /admin/reset` 重置。

**Q：`download_url` 回傳 `null`？**

`test_zips/` 目錄沒有對應的 `{ant_id}.zip`。確認檔案存在且命名正確。

**Q：換到其他主機後，`download_url` 仍指向 localhost？**

設定環境變數：

```bash
IWSC_BASE_URL=http://your-server-ip:8765 uvicorn main:app --host 0.0.0.0 --port 8765
```

**Q：Oracle 連線在 `init()` 拋出錯誤？**

Oracle `OracleTaskRepository.init()` 預設是 no-op。若資料表不存在，需要先由 DBA 執行建表 DDL，或在 `init()` 內加入 `CREATE TABLE` 邏輯（Oracle 23c 以上支援 `IF NOT EXISTS`）。
