"""
data_store.py
--------------
統一封裝所有資料讀寫邏輯（用 Google Sheets 當資料庫）。

【效能與多人使用的設計重點】
1. 讀取結果用 st.cache_data 快取 CACHE_TTL_SECONDS 秒（所有使用者共用同一份快取）；
   任何人新增／修改／刪除之後會立刻清掉快取，所以大家看到的永遠是最新資料，
   只有「直接在 Google 試算表手動改」才會最多延遲一個 TTL（App 上有「重新整理」按鈕）。
2. 下拉選單的 4 個類別合併成「一次讀取」(get_all_options)，不再讀 4 次。
3. 遇到 Google API 的頻率限制（429）會自動等待後重試，不會直接跳紅色錯誤畫面；
   讀取遇到暫時性的網路錯誤／伺服器錯誤（5xx）也會重試。
4. 所有「寫入」動作用同一把鎖序列化，避免多人同時新增／刪除時，
   因為列號位移而改到錯誤的列。
5. 快取需要真的去讀 Google 的時候，畫面上會顯示「讀取雲端資料中…」讓人知道在處理。

關於「可共用」(shareable)：代辦事項可以標記為「可共用」（例如只需 1 小時或半天就能完成、
或可以和其他工項共用移工）。派工時，兩筆日期重疊的派工紀錄，只有「雙方的事項都是可共用」
才允許同一位移工同時出現；只要其中一方不可共用就擋住。

注意：TODO_HEADERS 裡仍保留 "urgency"、"workers" 欄位以維持既有 Google Sheet 的欄位
結構不被打亂，但這兩個欄位目前都已不使用（緊急程度由 urgency.py 依結束日期即時計算，
移工改記錄在 Dispatches 分頁）。
"""

import functools
import json
import os
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import gspread
import requests
from google.oauth2.service_account import Credentials

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]

# 讀取快取秒數。調大＝更快但「直接改試算表」要等比較久才看得到；調小＝更即時但更容易變慢。
CACHE_TTL_SECONDS = 120

TODO_HEADERS = [
    "id", "start_date", "end_date", "task", "location", "urgency",
    "work_item", "type", "completed", "created_at", "last_reminder_at",
    "image_url", "engineer", "workers", "shareable", "remind_only", "event_time",
]
EXP_HEADERS = ["id", "work_item", "source", "details", "mistakes", "created_at"]
OPTION_HEADERS = ["category", "value"]
DISPATCH_HEADERS = ["id", "todo_id", "start_date", "end_date", "workers", "created_at",
                    "created_by", "updated_by", "shift"]
# 同步狀態（網頁按「立即同步」→ 這裡留一個要求 → 公司電腦每分鐘看一次，有要求就去抓工時並把結果寫回來）
SYNC_HEADERS = ["key", "value", "updated_at"]
# 派工時段：shift 空白＝整天；否則是 SHIFT_OPTIONS 的複選，用「、」連接（例如「下午、加班」）
SHIFT_OPTIONS = ["上午", "下午", "加班"]
# 移工休假／回國：一筆紀錄＝一位移工在某段日期（含頭尾）不能派工
# weekdays：空白＝連續休假（start~end 每一天都休）；填 "6" 或 "5,6"（週一=0 … 週日=6）＝在 start~end
# 這段期間內「每週固定」這幾天休（例如每週日休）。
ABSENCE_HEADERS = ["id", "worker", "start_date", "end_date", "reason", "created_at", "weekdays"]
# 操作紀錄：誰、什麼時候、做了什麼（台灣時間存成字串，方便直接在試算表閱讀）
AUDIT_HEADERS = ["time", "operator", "action", "target", "detail"]
# 每人每天的實際工時（含加班，來自移工網站或匯入），key = date + worker_id
WORKHOUR_HEADERS = ["date", "worker_id", "hours", "source", "updated_at", "in_time", "out_time"]
# 獎勵時數：每人每天一筆（可多筆，匯出時加總）
REWARD_HEADERS = ["id", "date", "worker_id", "hours", "reason", "created_by", "created_at"]
ARCHIVE_SUFFIX = "_Archive"

# 移工名單用「、」分隔存成一個字串（一筆派工紀錄可能同時指派多位移工）
WORKERS_SEPARATOR = "、"

DEFAULT_OPTIONS = {
    "work_item": ["泥作", "木作", "水電", "連續壁"],
    "type": ["叫料", "派工", "查驗"],
    "engineer": ["林智捷", "孫永明", "黃元杰"],
    "worker": [
        "15020 黎文海", "15028 李文藥", "15030 阮進康", "15033 阮江南",
        "15034 阮英俊", "15038 高德", "15048 阮文財", "15049 馮孫昭",
        "9015 楊文豐", "FY-19 阮文情",
    ],
}


def split_workers(workers_str):
    """把儲存格裡用「、」分隔的移工字串拆回清單。"""
    if not workers_str:
        return []
    return [w.strip() for w in workers_str.split(WORKERS_SEPARATOR) if w.strip()]


def join_workers(workers_list):
    return WORKERS_SEPARATOR.join(workers_list)


def is_remind_only(todo):
    """這筆事項是否標記為「僅提醒」（例如開會：不需要派工，只要提醒大家）。舊資料沒有這欄，視為需要派工。"""
    return str((todo or {}).get("remind_only", "")).strip().upper() == "TRUE"


def normalize_time(value):
    """把 "9:30"、"14:00"、"1400" 之類的輸入整理成 "HH:MM"；空白回傳 ""；格式不對回傳 None。"""
    v = str(value or "").strip().replace("：", ":")
    if not v:
        return ""
    if v.isdigit() and len(v) in (3, 4):
        v = v[:-2] + ":" + v[-2:]
    parts = v.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return f"{h:02d}:{m:02d}"


def is_shareable(todo):
    """這筆代辦事項是否標記為「可共用」（舊資料沒有這個欄位，視為不可共用）。"""
    return str((todo or {}).get("shareable", "")).strip().upper() == "TRUE"


# ====================================================================
# 憑證與設定
# ====================================================================

def _get_credentials():
    try:
        import streamlit as st
        if "gcp_service_account" in st.secrets:
            info = dict(st.secrets["gcp_service_account"])
            return Credentials.from_service_account_info(info, scopes=SCOPES)
    except Exception:
        pass

    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if raw:
        info = json.loads(raw)
        return Credentials.from_service_account_info(info, scopes=SCOPES)

    raise RuntimeError(
        "找不到 Google 服務帳號憑證。"
        "請在 .streamlit/secrets.toml 設定 [gcp_service_account]，"
        "或設定環境變數 GOOGLE_SERVICE_ACCOUNT_JSON。"
    )


def _get_sheet_id():
    try:
        import streamlit as st
        if "GOOGLE_SHEET_ID" in st.secrets:
            return st.secrets["GOOGLE_SHEET_ID"]
    except Exception:
        pass
    sheet_id = os.environ.get("GOOGLE_SHEET_ID")
    if not sheet_id:
        raise RuntimeError("找不到 GOOGLE_SHEET_ID，請設定 secrets 或環境變數。")
    return sheet_id


# ====================================================================
# 快取、自動重試、寫入鎖
# ====================================================================

def _cache_resource(ttl=None):
    """在 Streamlit 環境下用 st.cache_resource 包裝；非 Streamlit 環境直接跳過快取。"""
    try:
        import streamlit as st
        return st.cache_resource(ttl=ttl, show_spinner=False)
    except Exception:
        def _noop(func):
            func.clear = lambda: None
            return func
        return _noop


def _cache_data(ttl=CACHE_TTL_SECONDS, spinner="讀取雲端資料中…"):
    """讀取函式的共用快取（所有使用者共用）。真的需要去 Google 讀取時，
    畫面上會顯示 spinner 文字；命中快取則瞬間回傳、不顯示任何東西。"""
    try:
        import streamlit as st
        return st.cache_data(ttl=ttl, show_spinner=spinner)
    except Exception:
        def _noop(func):
            func.clear = lambda: None
            return func
        return _noop


def _status_of(err):
    resp = getattr(err, "response", None)
    status = getattr(resp, "status_code", None)
    if status is None:
        status = getattr(err, "code", None)
    return status if isinstance(status, int) else None


def _retry_on_quota(retry_5xx, tries=4, base_delay=2.0):
    """
    遇到暫時性錯誤時，等一下再重試（等待 2、4、8 秒），而不是直接丟出錯誤。
    - 429（Google 頻率限制）：一律重試（請求被拒絕、沒有執行，重試是安全的）。
    - 5xx 與網路逾時：只有「讀取」才重試（retry_5xx=True）；寫入不重試，
      因為伺服器可能其實已經寫入成功，重試會造成重複資料。
    """
    def deco(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            delay = base_delay
            for attempt in range(1, tries + 1):
                try:
                    return func(*args, **kwargs)
                except gspread.exceptions.APIError as e:
                    status = _status_of(e)
                    retryable = status == 429 or (retry_5xx and status is not None and status >= 500)
                    if not retryable or attempt == tries:
                        raise
                except requests.exceptions.RequestException:
                    if not retry_5xx or attempt == tries:
                        raise
                time.sleep(delay)
                delay *= 2
        return wrapper
    return deco


_read_op = _retry_on_quota(retry_5xx=True)

# 同一個伺服器行程內，所有寫入動作共用一把鎖（可重入，因為 delete_todo 會呼叫 delete_dispatch）
_WRITE_LOCK = threading.RLock()


def _write_op(func):
    retrying = _retry_on_quota(retry_5xx=False)(func)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _WRITE_LOCK:
            return retrying(*args, **kwargs)
    return wrapper


# ====================================================================
# 連線、工作表
# ====================================================================

@_cache_resource()
def _client():
    return gspread.authorize(_get_credentials())


@_cache_resource(ttl=300)
@_read_op
def _open_spreadsheet():
    return _client().open_by_key(_get_sheet_id())


def _get_or_create_worksheet(ss, title, headers, seed_rows=None):
    try:
        ws = ss.worksheet(title)
    except gspread.exceptions.WorksheetNotFound:
        ws = ss.add_worksheet(title=title, rows=1000, cols=max(len(headers), 2))
        ws.append_rows([headers] + (seed_rows or []))
        return ws

    existing = ws.row_values(1)
    if existing != headers:
        ws.update(values=[headers], range_name="A1")
    return ws


@_cache_resource(ttl=300)
@_read_op
def _todo_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Todos", TODO_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _exp_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Experiences", EXP_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _option_ws():
    seed_rows = [
        [category, v]
        for category, values in DEFAULT_OPTIONS.items()
        for v in values
    ]
    return _get_or_create_worksheet(
        _open_spreadsheet(), "Options", OPTION_HEADERS, seed_rows=seed_rows
    )


@_cache_resource(ttl=300)
@_read_op
def _dispatch_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Dispatches", DISPATCH_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _absence_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "WorkerAbsences", ABSENCE_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _workhour_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "WorkHours", WORKHOUR_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _reward_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Rewards", REWARD_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _sync_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "SyncState", SYNC_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _audit_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "AuditLog", AUDIT_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _todo_archive_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Todos" + ARCHIVE_SUFFIX, TODO_HEADERS)


@_cache_resource(ttl=300)
@_read_op
def _dispatch_archive_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Dispatches" + ARCHIVE_SUFFIX, DISPATCH_HEADERS)


# ====================================================================
# 小工具
# ====================================================================

def _gen_id(prefix):
    return f"{prefix}-{int(time.time())}-{uuid.uuid4().hex[:6]}"


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _row_to_dict(headers, row):
    row = list(row) + [""] * (len(headers) - len(row))
    return dict(zip(headers, row))


def _find_row_index(ws, headers, row_id):
    """只讀 id 那一欄，找出該筆資料在第幾列（第 1 列是標題）。"""
    ids = ws.col_values(headers.index("id") + 1)
    for i, val in enumerate(ids, start=1):
        if val == row_id:
            return i
    return None


def _find_row_with_total(ws, headers, row_id):
    """一次讀整張表，回傳（列號, 該列內容, 目前總列數），找不到時列號與內容為 None。"""
    values = ws.get_all_values()
    id_col = headers.index("id")
    for i, row in enumerate(values, start=1):
        if len(row) > id_col and row[id_col] == row_id:
            return i, row, len(values)
    return None, None, len(values)


def _find_row(ws, headers, row_id):
    """一次讀整張表，同時回傳（列號, 該列內容），比分開讀少一次 API 呼叫。"""
    idx, row, _ = _find_row_with_total(ws, headers, row_id)
    return idx, row


# ====================================================================
# 圖片上傳
# ====================================================================

def _get_imgbb_api_key():
    try:
        import streamlit as st
        if "IMGBB_API_KEY" in st.secrets:
            return st.secrets["IMGBB_API_KEY"]
    except Exception:
        pass
    return os.environ.get("IMGBB_API_KEY")


def upload_image(file_bytes, filename, mime_type):
    """把圖片上傳到 ImgBB（免費圖片託管，不需要登入或 OAuth），回傳可直接顯示的網址。"""
    api_key = _get_imgbb_api_key()
    if not api_key:
        raise RuntimeError(
            "找不到 IMGBB_API_KEY。請先到 https://api.imgbb.com/ 免費申請一組 API Key，"
            "再設進 secrets 的 IMGBB_API_KEY。"
        )

    resp = requests.post(
        "https://api.imgbb.com/1/upload",
        params={"key": api_key},
        files={"image": (filename, file_bytes, mime_type)},
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"ImgBB 上傳失敗 ({resp.status_code}): {resp.text}")

    data = resp.json()
    if not data.get("success"):
        raise RuntimeError(f"ImgBB 上傳失敗：{data}")

    return data["data"]["url"]


# ====================================================================
# 代辦事項
# ====================================================================

@_cache_data()
@_read_op
def get_todos():
    return _todo_ws().get_all_records(expected_headers=TODO_HEADERS)


@_write_op
def add_todo(start_date, end_date, task, location, work_item, type_,
             image_url="", engineer="", workers="", shareable=False,
             remind_only=False, event_time=""):
    """新增代辦事項。緊急程度不由使用者傳入，一律由到期日自動判定。"""
    row = {
        "id": _gen_id("todo"),
        "start_date": start_date,
        "end_date": end_date,
        "task": task,
        "location": location,
        "urgency": "",  # 不再使用，保留欄位只為了不打亂既有試算表結構
        "work_item": work_item,
        "type": type_,
        "completed": "FALSE",
        "created_at": _now_iso(),
        "last_reminder_at": "",
        "image_url": image_url,
        "engineer": engineer,
        "workers": workers,
        "shareable": "TRUE" if shareable else "FALSE",
        "remind_only": "TRUE" if remind_only else "FALSE",
        "event_time": event_time or "",
    }
    _todo_ws().append_row([row[h] for h in TODO_HEADERS])
    get_todos.clear()
    return row


@_write_op
def update_todo(todo_id, **fields):
    ws = _todo_ws()
    idx, row_values = _find_row(ws, TODO_HEADERS, todo_id)
    if not idx:
        raise ValueError(f"找不到 id={todo_id} 的代辦事項")
    current = _row_to_dict(TODO_HEADERS, row_values)
    current.update(fields)
    ws.update(values=[[current[h] for h in TODO_HEADERS]], range_name=f"A{idx}")
    get_todos.clear()


@_write_op
def delete_todo(todo_id):
    ws = _todo_ws()
    idx = _find_row_index(ws, TODO_HEADERS, todo_id)
    if idx:
        ws.delete_rows(idx)
    get_todos.clear()
    for d in get_dispatches_for_todo(todo_id):
        delete_dispatch(d["id"])


def mark_completed(todo_id, completed=True):
    update_todo(todo_id, completed="TRUE" if completed else "FALSE")


def mark_reminder_sent(todo_id, when_iso=None):
    update_todo(todo_id, last_reminder_at=when_iso or _now_iso())


# ====================================================================
# 經驗分享
# ====================================================================

@_cache_data()
@_read_op
def get_experiences():
    return _exp_ws().get_all_records(expected_headers=EXP_HEADERS)


@_write_op
def add_experience(work_item, details, mistakes, source="我的經驗"):
    row = {
        "id": _gen_id("exp"),
        "work_item": work_item,
        "source": source,
        "details": details,
        "mistakes": mistakes,
        "created_at": _now_iso(),
    }
    _exp_ws().append_row([row[h] for h in EXP_HEADERS])
    get_experiences.clear()
    return row


@_write_op
def delete_experience(exp_id):
    ws = _exp_ws()
    idx = _find_row_index(ws, EXP_HEADERS, exp_id)
    if idx:
        ws.delete_rows(idx)
    get_experiences.clear()


# ====================================================================
# 選單選項（工項／類型／工程師／移工）
# ====================================================================

@_cache_data()
@_read_op
def get_all_options():
    """4 個類別一次讀完（只打 1 次 API），回傳 {類別: [選項, ...]}。"""
    records = _option_ws().get_all_records(expected_headers=OPTION_HEADERS)
    result = {}
    for r in records:
        result.setdefault(r["category"], []).append(r["value"])
    return result


def get_options(category):
    return list(get_all_options().get(category, []))


@_write_op
def add_option(category, value):
    value = value.strip()
    if not value:
        return
    if value in get_options(category):
        return
    _option_ws().append_row([category, value])
    get_all_options.clear()


@_write_op
def delete_option(category, value):
    ws = _option_ws()
    records = ws.get_all_records(expected_headers=OPTION_HEADERS)
    for i, r in enumerate(records, start=2):  # 第 1 列是標題，資料從第 2 列開始
        if r["category"] == category and r["value"] == value:
            ws.delete_rows(i)
            break
    get_all_options.clear()


# ====================================================================
# 派工紀錄（Dispatch）
# 一筆代辦事項可以有多筆派工紀錄，每筆有自己獨立的日期（預設只有選定那一天生效，
# 隔天自動不算數，除非明確選一段區間）與自己的移工名單。
# ====================================================================

@_cache_data()
@_read_op
def get_dispatches():
    return _dispatch_ws().get_all_records(expected_headers=DISPATCH_HEADERS)


def split_shifts(shift_str):
    """'下午、加班' → ['下午','加班']（固定照 上午→下午→加班 排序）；空白＝整天＝[]。"""
    got = {x.strip() for x in str(shift_str or "").replace(",", "、").split("、")}
    return [x for x in SHIFT_OPTIONS if x in got]


def join_shifts(shifts):
    return "、".join(x for x in SHIFT_OPTIONS if x in set(shifts or []))


def shift_set(shift_str):
    """用來判斷時段有沒有重疊：整天（沒選）＝三個時段全佔。"""
    return set(split_shifts(shift_str)) or set(SHIFT_OPTIONS)


def shift_task_label(task, shift_str):
    """顯示用：整天→『FDA借工』；選了時段→『下午FDA借工、加班FDA借工』。"""
    parts = split_shifts(shift_str)
    return "、".join(f"{x}{task}" for x in parts) if parts else task


def shift_suffix(shift_str):
    """附在移工名單後面的說明：『（下午、加班）』；整天回傳空字串。"""
    j = join_shifts(split_shifts(shift_str))
    return f"（{j}）" if j else ""


def split_dispatches_by_absence(dispatches, absences):
    """休假優先：長期（例如一整個月）的例行派工遇到某位移工休假時，系統自動把那幾天的工作「暫停」，
    把派工紀錄拆成好幾段來算——休假那幾天不含該移工，前後照常。
    只用在「顯示與計算」（週表、總表、工時派工欄、提醒、人日），試算表裡的原始派工紀錄不動，
    所以休假取消或改日期之後，派工會自動恢復。整段都沒人（全部休假）的區段會直接略過。"""
    by_worker = {}
    for a in absences:
        if a.get("worker"):
            by_worker.setdefault(a["worker"], []).append(a)
    if not by_worker:
        return list(dispatches)
    out = []
    for d in dispatches:
        ws = split_workers(d.get("workers", ""))
        try:
            s_, e_ = date.fromisoformat(d["start_date"]), date.fromisoformat(d["end_date"])
        except (ValueError, TypeError, KeyError):
            out.append(d)
            continue
        if not any(w in by_worker for w in ws) or (e_ - s_).days > 400:
            out.append(d)
            continue
        segs, cur = [], None
        for i in range((e_ - s_).days + 1):
            ds = (s_ + timedelta(days=i)).isoformat()
            present = tuple(w for w in ws if not any(
                absence_hits(a, ds, ds) for a in by_worker.get(w, []) if a.get("start_date") and a.get("end_date")))
            if cur and cur[2] == present:
                cur[1] = ds
            else:
                cur = [ds, ds, present]
                segs.append(cur)
        for a_, b_, pw in segs:
            if pw:
                out.append(dict(d, start_date=a_, end_date=b_, workers=join_workers(pw)))
    return out


def get_effective_dispatches():
    """扣掉休假之後的派工紀錄（見 split_dispatches_by_absence）。只供顯示／計算用，不要拿去編輯或刪除。"""
    return split_dispatches_by_absence(get_dispatches(), get_absences())


def get_effective_dispatches_for_todo(todo_id):
    return [d for d in get_effective_dispatches() if d["todo_id"] == todo_id]


def get_effective_dispatches_by_todo():
    grouped = {}
    for d in get_effective_dispatches():
        grouped.setdefault(d["todo_id"], []).append(d)
    return grouped


def get_dispatches_for_todo(todo_id):
    return [d for d in get_dispatches() if d["todo_id"] == todo_id]


def get_dispatches_by_todo():
    """一次把所有派工紀錄依事項分好組：{todo_id: [派工紀錄, ...]}。
    迴圈裡要逐筆查詢時請用這個，比每筆事項各呼叫一次 get_dispatches_for_todo 快很多。"""
    grouped = {}
    for d in get_dispatches():
        grouped.setdefault(d["todo_id"], []).append(d)
    return grouped


@_write_op
def add_dispatch(todo_id, start_date, end_date, workers, operator="", shift=""):
    row = {
        "id": _gen_id("dispatch"),
        "todo_id": todo_id,
        "start_date": start_date,
        "end_date": end_date,
        "workers": workers,
        "created_at": _now_iso(),
        "created_by": operator,
        "updated_by": "",
        "shift": shift,
    }
    _dispatch_ws().append_row([row[h] for h in DISPATCH_HEADERS])
    get_dispatches.clear()
    return row


@_write_op
def update_dispatch(dispatch_id, start_date, end_date, workers, operator="", shift=None):
    """修改一整筆派工紀錄的日期與移工名單（臨時換人、或調整連續日期的起迄）。"""
    ws = _dispatch_ws()
    idx, row_values = _find_row(ws, DISPATCH_HEADERS, dispatch_id)
    if not idx:
        raise ValueError(f"找不到 id={dispatch_id} 的派工紀錄（可能已被其他人刪除）")
    rec = _row_to_dict(DISPATCH_HEADERS, row_values)
    rec.update(start_date=start_date, end_date=end_date, workers=workers, updated_by=operator)
    if shift is not None:
        rec["shift"] = shift
    ws.update(values=[[rec[h] for h in DISPATCH_HEADERS]], range_name=f"A{idx}")
    get_dispatches.clear()
    return rec


@_write_op
def replace_dispatch_segment(dispatch_id, seg_start, seg_end, new_workers, operator="", new_shift=None):
    """
    把一筆「連續多天」的派工紀錄中的某一段日期換成別的移工，其餘日期維持原本的移工。
    例：10/6～10/10 派 A、B，10/8 那天 B 請假要換成 C → 會自動拆成
        10/6～10/7 A、B ／ 10/8 A、C ／ 10/9～10/10 A、B 共 3 筆。
    兩個動作（改原本那一列＋新增其餘列）合併成「一次」API 請求送出，
    這樣遇到 429 自動重試時不會變成改了一半。回傳拆完之後的所有紀錄。
    """
    ws = _dispatch_ws()
    idx, row_values, total_rows = _find_row_with_total(ws, DISPATCH_HEADERS, dispatch_id)
    if not idx:
        raise ValueError(f"找不到 id={dispatch_id} 的派工紀錄（可能已被其他人刪除）")
    rec = _row_to_dict(DISPATCH_HEADERS, row_values)

    s, e = date.fromisoformat(rec["start_date"]), date.fromisoformat(rec["end_date"])
    a, b = date.fromisoformat(seg_start), date.fromisoformat(seg_end)
    if not (s <= a <= b <= e):
        raise ValueError("要修改的日期必須落在這筆派工紀錄的日期範圍內")

    one_day = timedelta(days=1)
    old_shift = rec.get("shift", "")
    mid_shift = old_shift if new_shift is None else new_shift
    parts = []  # (起, 迄, 移工, 時段)
    if a > s:
        parts.append((s, a - one_day, rec["workers"], old_shift))
    parts.append((a, b, new_workers, mid_shift))
    if b < e:
        parts.append((b + one_day, e, rec["workers"], old_shift))

    # 第一段沿用原本那一列（保留 id 與建立時間），其餘各段新增在表格最後面
    first = parts[0]
    # 沒被改到的段落維持原本的人與派工人；被換人的那一段記錄是誰改的
    def _by(w, sh):
        return operator if (w != rec["workers"] or sh != old_shift) else rec.get("updated_by", "")
    result = [dict(rec, start_date=first[0].isoformat(), end_date=first[1].isoformat(),
                   workers=first[2], shift=first[3], updated_by=_by(first[2], first[3]))]
    data = [{"range": f"A{idx}", "values": [[result[0][h] for h in DISPATCH_HEADERS]]}]

    new_rows = []
    for ps, pe, pw, psh in parts[1:]:
        row = {"id": _gen_id("dispatch"), "todo_id": rec["todo_id"], "start_date": ps.isoformat(),
               "end_date": pe.isoformat(), "workers": pw, "created_at": _now_iso(),
               "created_by": rec.get("created_by", ""), "updated_by": _by(pw, psh), "shift": psh}
        result.append(row)
        new_rows.append([row[h] for h in DISPATCH_HEADERS])
    if new_rows:
        data.append({"range": f"A{total_rows + 1}", "values": new_rows})

    ws.batch_update(data)
    get_dispatches.clear()
    return result


@_write_op
def delete_dispatch(dispatch_id):
    ws = _dispatch_ws()
    idx = _find_row_index(ws, DISPATCH_HEADERS, dispatch_id)
    if idx:
        ws.delete_rows(idx)
    get_dispatches.clear()


# ====================================================================
# 移工休假／回國（WorkerAbsences）
# 預設所有移工都有上班；有登記的日期區間內，該移工不能被派工。
# ====================================================================

@_cache_data()
@_read_op
def get_absences():
    return _absence_ws().get_all_records(expected_headers=ABSENCE_HEADERS)


def parse_weekdays(value):
    """"5,6" → {5, 6}；空白或格式不對 → 空集合（代表不是每週固定型）。"""
    out = set()
    for x in str(value or "").replace("、", ",").split(","):
        x = x.strip()
        if x.isdigit() and 0 <= int(x) <= 6:
            out.add(int(x))
    return out


WEEKDAY_NAMES = ["一", "二", "三", "四", "五", "六", "日"]


def absence_hits(a, start_date, end_date):
    """這筆休假紀錄是否讓該移工在 [start_date, end_date]（ISO 字串）內至少有一天不能派工。"""
    lo, hi = max(a["start_date"], start_date), min(a["end_date"], end_date)
    if lo > hi:
        return False
    wd = parse_weekdays(a.get("weekdays"))
    if not wd:
        return True
    d, last = date.fromisoformat(lo), date.fromisoformat(hi)
    for _ in range(366):  # 最多檢查一年；每週固定型只要涵蓋 7 天一定會命中
        if d > last:
            break
        if d.weekday() in wd:
            return True
        d += timedelta(days=1)
    return False


def absent_workers_on(absences, start_date, end_date):
    """回傳 {移工: [讓他在 start~end 內無法派工的休假紀錄, ...]}（日期為 ISO 字串）。"""
    result = {}
    for a in absences:
        try:
            if absence_hits(a, start_date, end_date):
                result.setdefault(a["worker"], []).append(a)
        except (ValueError, TypeError):
            continue
    return result


AUTO_ABSENCE_REASON = "打卡系統休假"  # 由 uniwork 同步自動登記的休假，原因欄固定這個字串（用來辨識、可自動更新）


def _runs(days):
    """日期集合 → [(開始, 結束)]，連續的日子合併成一段（ISO 字串）。"""
    out = []
    for d in sorted(days):
        dd = date.fromisoformat(d)
        if out and date.fromisoformat(out[-1][1]) + timedelta(days=1) == dd:
            out[-1][1] = d
        else:
            out.append([d, d])
    return [tuple(x) for x in out]


@_write_op
def sync_site_leaves(leaves, read_days):
    """把移工打卡系統上的「休假」同步成代辦系統的休假紀錄（原因＝AUTO_ABSENCE_REASON）。
    leaves: {移工(選項字串): {休假日 ISO}}；read_days: 這次網站名單確實讀到的日期集合。
    只動 read_days 內的日子：網站上有休假就補上、已取消就移除；沒讀到的日子與手動登記的休假完全不動。
    手動登記已涵蓋的日子不重複新增。回傳 (新增天數, 移除天數)。"""
    ws = _absence_ws()
    values = ws.get_all_values()
    auto, manual = {}, {}
    for i, row in enumerate(values[1:], start=2):
        rec = _row_to_dict(ABSENCE_HEADERS, row)
        if not rec["worker"]:
            continue
        if rec["reason"] == AUTO_ABSENCE_REASON and not str(rec.get("weekdays", "")).strip():
            auto.setdefault(rec["worker"], []).append((i, rec))
        else:
            manual.setdefault(rec["worker"], []).append(rec)
    to_delete, to_add, n_add, n_del = [], [], 0, 0
    for w, site_days in leaves.items():
        old_days = set()
        for _i, rec in auto.get(w, []):
            try:
                d, last = date.fromisoformat(rec["start_date"]), date.fromisoformat(rec["end_date"])
            except ValueError:
                continue
            for _ in range(400):
                if d > last:
                    break
                old_days.add(d.isoformat())
                d += timedelta(days=1)
        desired = set()
        for d in site_days:
            if d in read_days and not any(absence_hits(m, d, d) for m in manual.get(w, []) if m["start_date"] and m["end_date"]):
                desired.add(d)
        new_days = {d for d in old_days if d not in read_days} | desired
        if new_days == old_days:
            continue
        n_add += len(new_days - old_days)
        n_del += len(old_days - new_days)
        to_delete += [i for i, _rec in auto.get(w, [])]
        for a, b in _runs(new_days):
            to_add.append([_gen_id("absence"), w, a, b, AUTO_ABSENCE_REASON, _now_iso(), ""])
    for i in sorted(to_delete, reverse=True):
        ws.delete_rows(i)
    if to_add:
        ws.append_rows(to_add)
    if to_delete or to_add:
        get_absences.clear()
    return n_add, n_del


@_write_op
def add_absences(workers, start_date, end_date, reason="", weekdays=""):
    """一次替多位移工登記同一段休假，用一次 API 請求寫入。"""
    rows = []
    for w in workers:
        rows.append({
            "id": _gen_id("absence"), "worker": w, "start_date": start_date,
            "end_date": end_date, "reason": reason, "created_at": _now_iso(),
            "weekdays": weekdays,
        })
    if rows:
        _absence_ws().append_rows([[r[h] for h in ABSENCE_HEADERS] for r in rows])
        get_absences.clear()
    return rows


@_write_op
def update_absence(absence_id, worker, start_date, end_date, reason="", weekdays=""):
    ws = _absence_ws()
    idx, row_values = _find_row(ws, ABSENCE_HEADERS, absence_id)
    if not idx:
        raise ValueError(f"找不到 id={absence_id} 的休假紀錄（可能已被其他人刪除）")
    rec = _row_to_dict(ABSENCE_HEADERS, row_values)
    rec.update(worker=worker, start_date=start_date, end_date=end_date, reason=reason, weekdays=weekdays)
    ws.update(values=[[rec[h] for h in ABSENCE_HEADERS]], range_name=f"A{idx}")
    get_absences.clear()
    return rec


@_write_op
def delete_absence(absence_id):
    ws = _absence_ws()
    idx = _find_row_index(ws, ABSENCE_HEADERS, absence_id)
    if idx:
        ws.delete_rows(idx)
    get_absences.clear()


@_write_op
def add_dispatches(records, operator=""):
    """一次新增多筆派工紀錄（複製派工用）。records: [(todo_id, start, end, workers_str[, shift]), ...]"""
    rows = [{
        "id": _gen_id("dispatch"), "todo_id": r[0], "start_date": r[1], "end_date": r[2],
        "workers": r[3], "created_at": _now_iso(), "created_by": operator, "updated_by": "",
        "shift": r[4] if len(r) > 4 else "",
    } for r in records]
    if rows:
        _dispatch_ws().append_rows([[r[h] for h in DISPATCH_HEADERS] for r in rows])
        get_dispatches.clear()
    return rows


# ====================================================================
# 工時（WorkHours）與獎勵時數（Rewards）
# ====================================================================

def worker_id_of(worker):
    """'15033 阮江南' → '15033'；沒有空白就整串當工號。"""
    parts = str(worker).strip().split(None, 1)
    return parts[0] if parts else ""


def worker_name_of(worker):
    parts = str(worker).strip().split(None, 1)
    return parts[1] if len(parts) > 1 else ""


@_cache_data()
@_read_op
def get_workhours():
    return _workhour_ws().get_all_records(expected_headers=WORKHOUR_HEADERS)


@_write_op
def upsert_workhours(records, source="import"):
    """records: [(date_iso, worker_id, hours)] 或 [(date_iso, worker_id, hours, 上班打卡, 下班打卡)]。
    同一天同一工號已存在就覆蓋，否則新增。
    全部合併成最多兩次寫入請求。回傳 (新增筆數, 更新筆數)。"""
    ws = _workhour_ws()
    values = ws.get_all_values()
    index = {}
    for i, row in enumerate(values[1:], start=2):
        if len(row) >= 2:
            index[(row[0], row[1])] = i
    now = _now_iso()
    updates, new_rows, seen = [], [], {}
    for rec in records:
        d, wid, h = rec[0], rec[1], rec[2]
        t_in, t_out = (rec[3], rec[4]) if len(rec) >= 5 else ("", "")
        seen[(str(d), str(wid))] = (h, t_in, t_out)  # 同一批裡重複的以最後一筆為準
    for key, (h, t_in, t_out) in seen.items():
        row = [key[0], key[1], h, source, now, t_in, t_out]
        if key in index:
            updates.append({"range": f"A{index[key]}", "values": [row]})
        else:
            new_rows.append(row)
    if updates:
        ws.batch_update(updates)
    if new_rows:
        ws.append_rows(new_rows)
    get_workhours.clear()
    return len(new_rows), len(updates)


@_write_op
def replace_uniwork_month(records, month, source="uniwork自動", date_from=None, date_to=None):
    """以「最新匯出檔」為準同步某個月：先覆蓋／新增 records，
    再把這個月內「先前由 uniwork 寫入、但最新檔案已不存在」的列刪掉
    （例如現場事後把某天改成排休、或更正了打卡）。手動匯入／手動輸入的列不會被刪。
    date_from／date_to（ISO 日期）有給時，只處理這段區間：區間外的舊列一律不動。
    回傳 (新增, 覆蓋, 刪除) 筆數。"""
    n_new, n_upd = upsert_workhours(records, source=source)
    keep = {(str(r[0]), str(r[1])) for r in records}
    ws = _workhour_ws()
    values = ws.get_all_values()
    stale = [i for i, row in enumerate(values[1:], start=2)
             if len(row) >= 4 and str(row[0]).startswith(month)
             and str(row[3]).startswith("uniwork") and (str(row[0]), str(row[1])) not in keep
             and (not date_from or str(row[0]) >= date_from) and (not date_to or str(row[0]) <= date_to)]
    for i in sorted(stale, reverse=True):
        ws.delete_rows(i)
    if stale:
        get_workhours.clear()
    return n_new, n_upd, len(stale)


@_cache_data()
@_read_op
def get_rewards():
    return _reward_ws().get_all_records(expected_headers=REWARD_HEADERS)


@_write_op
def add_reward(date_iso, worker_id, hours, reason="", created_by=""):
    row = {"id": _gen_id("reward"), "date": date_iso, "worker_id": worker_id, "hours": hours,
           "reason": reason, "created_by": created_by, "created_at": _now_iso()}
    _reward_ws().append_row([row[h] for h in REWARD_HEADERS])
    get_rewards.clear()
    return row


@_write_op
def update_reward(reward_id, date_iso, worker_id, hours, reason=""):
    """修改一筆獎勵時數（日期、移工、時數、原因）；建立者與建立時間維持不變。"""
    ws = _reward_ws()
    idx, row_values = _find_row(ws, REWARD_HEADERS, reward_id)
    if not idx:
        raise ValueError("找不到這筆獎勵時數（可能已被其他人刪除）")
    rec = _row_to_dict(REWARD_HEADERS, row_values)
    rec.update(date=date_iso, worker_id=worker_id, hours=hours, reason=reason)
    ws.update(values=[[rec[h] for h in REWARD_HEADERS]], range_name=f"A{idx}")
    get_rewards.clear()
    return rec


@_write_op
def delete_reward(reward_id):
    ws = _reward_ws()
    idx = _find_row_index(ws, REWARD_HEADERS, reward_id)
    if idx:
        ws.delete_rows(idx)
    get_rewards.clear()


# ====================================================================
# 操作紀錄（AuditLog）：誰在什麼時候做了什麼。寫入失敗絕不影響主要操作。
# ====================================================================

def log_action(operator, action, target="", detail=""):
    try:
        now_local = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")
        with _WRITE_LOCK:
            _audit_ws().append_row([now_local, operator or "（未具名）", action, target, detail])
        get_audit_log.clear()
    except Exception as e:  # 紀錄只是輔助，不能讓使用者的存檔失敗
        print(f"操作紀錄寫入失敗（略過）：{e}")


@_cache_data(ttl=60)
@_read_op
def get_audit_log():
    return _audit_ws().get_all_records(expected_headers=AUDIT_HEADERS)


# ====================================================================
# 封存與備份
# ====================================================================

@_cache_data()
@_read_op
def get_archived_todos():
    return _todo_archive_ws().get_all_records(expected_headers=TODO_HEADERS)


@_cache_data()
@_read_op
def get_archived_dispatches():
    return _dispatch_archive_ws().get_all_records(expected_headers=DISPATCH_HEADERS)


def _move_rows_to_archive(ws, headers, archive_ws, ids_to_move):
    """把 ws 裡 id 在 ids_to_move 的列搬到封存分頁。順序刻意是：
    ① 先把要封存的列「複製」進封存分頁 → ② 用剩下的列覆蓋主表上半部 → ③ 清掉多出來的尾巴。
    萬一中途失敗，最糟只是資料同時存在兩邊（重複），不會遺失任何一筆。"""
    values = ws.get_all_values()
    if len(values) <= 1:
        return 0
    id_col = headers.index("id")
    keep, move = [], []
    for row in values[1:]:
        (move if len(row) > id_col and row[id_col] in ids_to_move else keep).append(row)
    if not move:
        return 0
    width = len(headers)
    pad = lambda r: (list(r) + [""] * width)[:width]
    archive_ws.append_rows([pad(r) for r in move])
    if keep:
        ws.update(values=[pad(r) for r in keep], range_name="A2")
    old_last = len(values)
    new_last = 1 + len(keep)
    if old_last > new_last:
        ws.batch_clear([f"A{new_last + 1}:{chr(ord('A') + width - 1)}{old_last}"])
    return len(move)


@_write_op
def archive_completed_before(cutoff_date_iso):
    """把「已完成、且結束日期早於 cutoff」的事項（連同它們的派工紀錄）搬到封存分頁。回傳搬走的事項數。"""
    todos = get_todos()
    ids = {t["id"] for t in todos
           if str(t.get("completed", "")).strip().upper() == "TRUE"
           and t.get("end_date") and t["end_date"] < cutoff_date_iso}
    if not ids:
        return 0
    n = _move_rows_to_archive(_todo_ws(), TODO_HEADERS, _todo_archive_ws(), ids)
    _move_rows_to_archive(
        _dispatch_ws(), DISPATCH_HEADERS, _dispatch_archive_ws(),
        {d["id"] for d in get_dispatches() if d["todo_id"] in ids},
    )
    for fn in (get_todos, get_dispatches, get_archived_todos, get_archived_dispatches):
        fn.clear()
    return n


# ====================================================================
# 一鍵清除所有快取（App 上的「重新整理」按鈕用）
# ====================================================================

def _parse_iso(s_):
    try:
        d_ = datetime.fromisoformat(str(s_))
        return d_ if d_.tzinfo else d_.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


@_read_op
def get_sync_state():
    """目前的同步狀態（不快取，每次讀最新）：{key: value}。"""
    return {str(r["key"]): str(r["value"]) for r in _sync_ws().get_all_records(expected_headers=SYNC_HEADERS)}



# ====================================================================
# 越南文詞庫（Glossary）：中文 → 越南文，AI 翻過的會存起來，人工改過的優先
# ====================================================================
GLOSSARY_HEADERS = ["zh", "vi", "source", "updated_at"]


@_cache_resource(ttl=300)
@_read_op
def _glossary_ws():
    return _get_or_create_worksheet(_open_spreadsheet(), "Glossary", GLOSSARY_HEADERS)


@_read_op
def get_glossary():
    """不快取，每次讀最新：[{zh, vi, source, updated_at}]。"""
    return _glossary_ws().get_all_records(expected_headers=GLOSSARY_HEADERS)


@_write_op
def add_glossary_ai(pairs, source="ai"):
    """pairs: {中文: 越南文}。只新增沒有的詞，已存在（尤其是人工改過的）絕不覆蓋。"""
    ws = _glossary_ws()
    have = {str(r[0]).strip() for r in ws.get_all_values()[1:] if r}
    now = _now_iso()
    rows = [[zh, vi, source, now] for zh, vi in pairs.items() if zh.strip() and zh.strip() not in have]
    if rows:
        ws.append_rows(rows)


@_write_op
def save_glossary(rows):
    """整張詞庫存回去(網站的詞庫編輯器用)。rows: [{zh, vi, source}]；被改過的列標成 manual。"""
    ws = _glossary_ws()
    now = _now_iso()
    out = [GLOSSARY_HEADERS] + [[str(r["zh"]).strip(), str(r["vi"]).strip(), str(r.get("source", "manual")), now]
                                for r in rows if str(r.get("zh", "")).strip()]
    ws.clear()
    ws.update(values=out, range_name="A1")

@_write_op
def set_sync_state(**kv):
    """寫入／更新同步狀態的幾個欄位（沒有就新增一列）。"""
    ws = _sync_ws()
    rows = ws.get_all_values()
    index = {str(r[0]): i + 1 for i, r in enumerate(rows) if r}
    now = _now_iso()
    for k, v in kv.items():
        if k in index:
            ws.update(values=[[k, str(v), now]], range_name=f"A{index[k]}")
        else:
            ws.append_row([k, str(v), now])
            index[k] = len(rows) + 1
            rows.append([k])


def sync_is_busy(state):
    """已經有同步在等待（10 分鐘內送出）或進行中（20 分鐘內開始）就算忙碌；超過時間視為卡住，可以重新要求。"""
    now = datetime.now(timezone.utc)
    st_ = state.get("status", "")
    if st_ == "pending":
        t0 = _parse_iso(state.get("requested_at"))
        return bool(t0 and now - t0 < timedelta(minutes=10))
    if st_ == "running":
        t0 = _parse_iso(state.get("started_at"))
        return bool(t0 and now - t0 < timedelta(minutes=20))
    return False


def request_sync(operator="", date_from="", date_to=""):
    """網頁上按「立即同步」：留下一筆要求，由公司電腦執行。回傳 (成功與否, 說明)。
    date_from／date_to（ISO 日期）有給就只同步這段區間；沒給就維持原本（當月＋上個月）。"""
    state = get_sync_state()
    if sync_is_busy(state):
        return False, "已經有一筆同步在等待或進行中，請稍候。"
    set_sync_state(status="pending", requested_at=_now_iso(), requested_by=operator, message="",
                   range_from=date_from or "", range_to=date_to or "")
    return True, "已送出同步要求，公司電腦會在 1～2 分鐘內開始。"


def mwms_is_busy(state):
    """「寫入公司系統(mwms)」已經有要求在等待(10 分鐘內)或進行中(60 分鐘內開始)就算忙碌。"""
    now = datetime.now(timezone.utc)
    st_ = state.get("mwms_status", "")
    if st_ == "pending":
        t0 = _parse_iso(state.get("mwms_requested_at"))
        return bool(t0 and now - t0 < timedelta(minutes=10))
    if st_ == "running":
        t0 = _parse_iso(state.get("mwms_started_at"))
        return bool(t0 and now - t0 < timedelta(minutes=60))
    return False


def request_mwms(mode, date_from, date_to, operator=""):
    """網頁上按「檢查」或「確認寫入」：留下一筆要求，由公司電腦的工時小幫手執行。
    mode: "check"(只比對、不寫入) 或 "write"(依週表寫入公司系統)。回傳 (成功與否, 說明)。"""
    if mode not in ("check", "write"):
        return False, "模式不正確。"
    state = get_sync_state()
    if mwms_is_busy(state):
        return False, "已經有一筆要求在等待或進行中，請稍候。"
    set_sync_state(mwms_status="pending", mwms_mode=mode, mwms_from=date_from, mwms_to=date_to,
                   mwms_requested_at=_now_iso(), mwms_by=operator, mwms_message="")
    return True, "已送出要求，公司電腦會在 1～2 分鐘內開始。"


def clear_all_caches():
    for fn in (get_todos, get_dispatches, get_experiences, get_all_options, get_absences,
               get_audit_log, get_archived_todos, get_archived_dispatches, get_workhours, get_rewards):
        fn.clear()
    for fn in (_todo_ws, _exp_ws, _option_ws, _dispatch_ws, _absence_ws, _audit_ws,
               _todo_archive_ws, _dispatch_archive_ws, _workhour_ws, _reward_ws, _open_spreadsheet):
        clear = getattr(fn, "clear", None)
        if clear:
            clear()
