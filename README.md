# iWISC 外部 AOI 系統模擬服務

這個服務模擬 iWISC AOI 外部系統，供 CIM Hybrid Edge Platform 整合測試使用。
服務使用 FastAPI + SQLite，**獨立運行**，不依賴 CIM platform 任何程式碼。

---

## 環境需求

- Python **3.10+**（使用 `X | Y` union type 語法）

---

## 快速啟動

### 1. 建立虛擬環境（建議）

```bash
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

### 2. 安裝相依套件

```bash
pip install -r requirements.txt
```

### 3. 啟動服務（port 8765）

```bash
uvicorn main:app --port 8765 --reload
```

服務啟動後會自動：
- 建立 SQLite 資料庫 `iwsc.db`
- 寫入 5 筆種子 AOI 任務（若 DB 為空）

### 4. Swagger UI

開啟瀏覽器前往：

```
http://localhost:8765/docs
```

---

## API 端點總覽

| 方法 | 路徑 | 說明 |
|------|------|------|
| `GET` | `/health` | 健康檢查 |
| `GET` | `/tasks` | 回傳所有待標注任務（`ant_active=0`） |
| `GET` | `/getAntList` | 同 `/tasks`，供 CIM RestConnector 呼叫的 compat alias |
| `POST` | `/getAntTaskDetail` | 回傳任務 ZIP 下載 URL（有測試資料則回傳 HTTP URL，否則 null） |
| `GET` | `/files/{filename}` | 提供測試 ZIP 下載（`test_zips/` 目錄） |
| `PATCH` | `/tasks/{ant_id}/claim` | 認領任務，將 `ant_active` 從 `0` → `1` |
| `POST` | `/tasks/{ant_id}/result` | 接收平台回傳的標注結果，並將任務標記為已完成（`ant_active=2`） |
| `GET` | `/tasks/{ant_id}/result` | 查詢該任務已收到的標注結果（debug 用） |
| `GET` | `/admin/tasks` | 回傳所有任務（含所有狀態，debug 用） |
| `POST` | `/admin/reset` | 將所有任務重設回 `ant_active=0`，供重複測試使用 |

### `ant_active` 狀態說明

| 值 | 意義 |
|----|------|
| `0` | 待標注（平台可拉取） |
| `1` | 已認領（平台已取得 ZIP） |
| `2` | 已完成（平台已回傳結果） |

---

## 種子資料

服務啟動時，若資料庫為空，會自動寫入以下 5 筆任務：

| ant_id | lot_id | eqp_id | recipe | ant_period |
|--------|--------|--------|--------|------------|
| IWSC-2026-001 | L001 | AOI-A3 | DRAM_256G | 2026-05-26 |
| IWSC-2026-002 | L002 | AOI-B1 | NAND_512G | 2026-05-27 |
| IWSC-2026-003 | L003 | AOI-A3 | DRAM_256G | 2026-05-28 |
| IWSC-2026-004 | L004 | AOI-B1 | NAND_512G | 2026-05-29 |
| IWSC-2026-005 | L005 | AOI-A3 | DRAM_256G | 2026-05-30 |

---

## 測試 ZIP 資料（`test_zips/`）

`test_zips/` 目錄預建了 6 個任務的 ZIP 包裹，供 CIM platform 完整整合測試（ZIP 下載 → 解壓 → 解析標注）使用：

| ZIP 檔案 | 影像 | COCO 標注數 | 缺陷類型 |
|----------|------|-------------|---------|
| `IWSC-2026-001.zip` | - | - | - |
| `IWSC-2026-002.zip` | - | - | - |
| `IWSC-2026-003.zip` | - | - | - |
| `IWSC-2026-004.zip` | `wafer_001.png`, `wafer_002.png`（64×64） | 3 | scratch, particle, void |
| `IWSC-2026-005.zip` | `chip_A01.png`, `chip_A02.png`（48×48） | 2 | bridge, missing |
| `IWSC-2026-006.zip` | `die_X1.png`（32×32） | 1 | crack |

ZIP 結構符合平台規範：
```
images/
  wafer_001.png
  wafer_002.png
annotations.json   ← COCO 格式
```

`getAntTaskDetail` 會自動判斷：有對應 ZIP 則回傳 `http://localhost:8765/files/{ant_id}.zip`，否則回傳 `null`。

---

## 資料庫結構

資料庫檔案：`./iwsc.db`（與執行目錄同層，已列入 `.gitignore`）

### `iwsc_tasks`

| 欄位 | 型別 | 說明 |
|------|------|------|
| `ant_id` | TEXT PK | 任務唯一識別碼 |
| `ant_period` | TEXT | 任務時間（UTC ISO8601） |
| `external_context` | TEXT | JSON 字串，含 lot_id / eqp_id / recipe |
| `ant_active` | INTEGER | 0=待標注 / 1=已認領 / 2=已完成 |
| `created_at` | TEXT | 建立時間（UTC ISO8601） |
| `updated_at` | TEXT | 最後更新時間（UTC ISO8601） |

### `iwsc_results`

| 欄位 | 型別 | 說明 |
|------|------|------|
| `id` | INTEGER PK | 自動遞增 |
| `ant_id` | TEXT | 對應的任務 ID |
| `platform_task_id` | TEXT | CIM 平台的 task UUID |
| `annotation_json` | TEXT | 標注結果（JSON 字串） |
| `new_classification` | TEXT | 最終分類（如 OK / NG） |
| `annotated_by` | TEXT | 標注者 |
| `received_at` | TEXT | 接收時間（UTC ISO8601） |

---

## 重置測試環境

### 方法一：API 重置（推薦，不需重啟服務）

```bash
curl -X POST http://localhost:8765/admin/reset
```

將所有任務的 `ant_active` 重設回 `0`，結果資料保留。

### 方法二：刪除資料庫後重啟

```bash
# Windows
del iwsc.db

# macOS / Linux
rm iwsc.db
```

重啟服務後會重新建立 DB 並植入種子資料。

---

## 與 CIM Platform 的整合鏈路

```
CIM module_022  →  register_tenant(server_host_name="http://localhost:8765")
CIM module_023  →  GET  /getAntList            ← 拉取待標注任務列表
CIM module_023  →  POST /getAntTaskDetail       ← 取得 ZIP download_url
                       ↓ 下載 /files/{ant_id}.zip
                       ↓ 解壓 images/ + 解析 annotations.json
CIM module_024  →  標注員操作，完成後...
                →  POST /tasks/{ant_id}/result  ← deliver_result 回饋
CIM module_025  →  export_result_zip()          ← Sponsor 下載結果
```
