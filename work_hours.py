"""工時單（Excel「工時表」分頁）匯出，以及從網站匯出檔／貼上文字匯入工時的解析。
這個檔案不碰 Google Sheets，只做純運算，方便獨立測試。"""
import calendar
import io
import re
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

FONT = "微軟正黑體"
THIN = Side(style="thin")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
TITLE = "個人工時與獎勵紀錄 (Bảng Theo Dõi Giờ Công Và Thưởng)"
LABEL_HOURS = "實際工時 (Giờ công)"
LABEL_REWARD = "獎勵時數 (Giờ thưởng)"
LABEL_NOTE = "備註 (Ghi chú)"


def _num(v):
    """數字轉乾淨：10.0 → 10；空值 → None。"""
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return int(f) if f == int(f) else round(f, 2)


def absence_note(absence):
    """休假紀錄 → 工時表備註文字：原因含「回國」寫「返國」，其餘寫「休」（有填原因就用原因）。"""
    reason = str(absence.get("reason", "")).strip()
    if "回國" in reason or "返國" in reason:
        return "返國"
    return "休"


def build_timesheet_xlsx(year, month, workers, hours, rewards, notes, engineer="", site_name=""):
    """
    workers: [(工號, 姓名)]
    hours:   {(date_iso, 工號): 時數}   實際工時（含加班）
    rewards: {(date_iso, 工號): 時數}   獎勵時數（同一天多筆請先加總）
    notes:   {(date_iso, 工號): 文字}   備註（休、返國、獎勵原因…）
    回傳 .xlsx 的 bytes，只有一個分頁「工時表」，版面仿照現場使用的工時單：
    左半 1~15 日、右半 16~月底，每位移工 3 列（實際工時／獎勵時數／備註），最後一列工程師簽名。
    """
    wb = Workbook()
    ws = wb.active
    ws.title = "工時表"
    ndays = calendar.monthrange(year, month)[1]
    # (起始欄, 日期清單)；左半 A=工號 B=時數 C..Q=15 天；R 留白；右半 S=工號 T=時數 U..AJ=16 天
    blocks = [(1, list(range(1, 16))), (19, list(range(16, 32)))]

    def font(sz, bold=True):
        return Font(name=FONT, size=sz, bold=bold)

    def put(r, c, v, sz=12, h="center", wrap=False, fmt=None, border=True):
        cell = ws.cell(r, c, v)
        cell.font = font(sz)
        cell.alignment = Alignment(horizontal=h, vertical="center", wrap_text=wrap)
        if border:
            cell.border = BORDER
        if fmt:
            cell.number_format = fmt
        return cell

    title_text = TITLE if not site_name else f"{TITLE}　{site_name}　{year}年{month}月"
    ws.merge_cells("A1:Q1")
    ws.merge_cells("S1:AJ1")
    put(1, 1, title_text, 18, border=False)
    put(1, 19, title_text, 18, border=False)
    ws.row_dimensions[1].height = 27

    for c0, days in blocks:
        put(2, c0, "工號", 14, "left")
        put(2, c0 + 1, "時數", 14, "left")
        for i, d in enumerate(days):
            if d <= ndays:
                put(2, c0 + 2 + i, date(year, month, d), 14, fmt="m/d;@")
            else:
                put(2, c0 + 2 + i, None, 14)
    ws.row_dimensions[2].height = 31.2

    row = 3
    for wid, name in workers:
        for c0, days in blocks:
            put(row, c0, wid, 16, "left")
            ws.merge_cells(start_row=row + 1, start_column=c0, end_row=row + 2, end_column=c0)
            put(row + 1, c0, name, 16)
            put(row + 2, c0, None, 16)
            put(row, c0 + 1, LABEL_HOURS, 12, "left")
            put(row + 1, c0 + 1, LABEL_REWARD, 12, "left")
            put(row + 2, c0 + 1, LABEL_NOTE, 12, "left")
            for i, d in enumerate(days):
                col = c0 + 2 + i
                if d > ndays:
                    for k in range(3):
                        put(row + k, col, None)
                    continue
                key = (date(year, month, d).isoformat(), wid)
                put(row, col, _num(hours.get(key)))
                put(row + 1, col, _num(rewards.get(key)))
                put(row + 2, col, notes.get(key) or None, wrap=True)
        for k in range(3):
            ws.row_dimensions[row + k].height = 31.2
        row += 3

    # 工程師簽名列
    for c0, days in blocks:
        put(row, c0, "工程師簽名", 18)
        put(row, c0 + 1, None)
        for i, d in enumerate(days):
            put(row, c0 + 2 + i, engineer if d <= ndays and engineer else None)
    ws.row_dimensions[row].height = 31.2
    sign_row = row

    # 本月彙總（供和移工網站核對）
    row = sign_row + 3
    put(row, 1, f"各移工{month}月工時", 18, "left", border=False)
    put(row + 1, 1, "*用於移工網站系統核對作業*", 12, "left", border=False)
    for i, h in enumerate(["移工工號", "總工時(含加班)", "獎勵工時", "本月總時數"]):
        put(row + 2, 1 + i, h, 12, "left")
    r = row + 3
    for wid, _name in workers:
        tot = sum(_num(hours.get((date(year, month, d).isoformat(), wid))) or 0 for d in range(1, ndays + 1))
        rew = sum(_num(rewards.get((date(year, month, d).isoformat(), wid))) or 0 for d in range(1, ndays + 1))
        put(r, 1, wid, 12, "left")
        put(r, 2, _num(tot) or 0, 12)
        put(r, 3, _num(rew) or 0, 12)
        put(r, 4, _num(tot + rew) or 0, 12)
        r += 1

    widths = {1: 21.3, 2: 27.1, 18: 3, 19: 21.3, 20: 28.6}
    for c in range(1, 37):
        ws.column_dimensions[get_column_letter(c)].width = widths.get(c, 9.5)
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = 0.24
    ws.freeze_panes = "C3"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 匯入：把網站匯出的表格（CSV／Excel／貼上文字）轉成 [(日期, 工號, 時數)]
# ---------------------------------------------------------------------------

DATE_KEYS = ("日期", "date", "出勤日", "工作日")
ID_KEYS = ("工號", "編號", "護照", "id", "no")
HOUR_KEYS = ("總工時", "工時", "時數", "hours", "小時")


def guess_column(columns, keys):
    """依關鍵字猜欄位，越前面的關鍵字越優先；猜不到回傳 None。"""
    cols = [str(c) for c in columns]
    for k in keys:
        for c in cols:
            if k.lower() in c.lower():
                return c
    return None


def parse_date(v, default_year=None):
    """支援 2026-12-01、2026/12/1、12/1、民國 115/12/01、datetime；失敗回傳 None。"""
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if not s:
        return None
    m = re.match(r"^(\d{2,4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 1911:
            y += 1911
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    m = re.match(r"^(\d{1,2})[-/.](\d{1,2})$", s)
    if m and default_year:
        try:
            return date(default_year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def to_hours(v):
    """'10'、'10.5'、'10小時'、'10:30' 都轉成數字；失敗回傳 None。"""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    m = re.match(r"^(\d+):(\d{2})$", s)
    if m:
        return round(int(m.group(1)) + int(m.group(2)) / 60, 2)
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group()) if m else None


def rows_from_table(df, date_col, id_col, hours_cols, fixed_date=None, valid_ids=None):
    """df: pandas DataFrame。hours_cols 可多欄（例如「正常工時」＋「加班」會相加）。
    date_col=None 時用 fixed_date。回傳 (records, skipped)；
    records=[(date_iso, 工號, 時數)]，同一天同一工號多列會相加；skipped=[說明文字]。"""
    acc, skipped = {}, []
    for i, r in df.iterrows():
        wid = str(r[id_col]).strip()
        if wid.endswith(".0") and wid[:-2].isdigit():
            wid = wid[:-2]
        if not wid or wid.lower() == "nan":
            continue
        d = fixed_date if date_col is None else parse_date(r[date_col], fixed_date.year if fixed_date else None)
        if not d:
            skipped.append(f"第 {i + 1} 列：日期無法辨識（{r[date_col] if date_col else ''}）")
            continue
        vals = [to_hours(r[c]) for c in hours_cols]
        vals = [v for v in vals if v is not None]
        if not vals:
            skipped.append(f"第 {i + 1} 列（{wid}）：沒有工時數字")
            continue
        if valid_ids is not None and wid not in valid_ids:
            skipped.append(f"第 {i + 1} 列：工號 {wid} 不在移工名單內")
            continue
        key = (d.isoformat(), wid)
        acc[key] = acc.get(key, 0) + sum(vals)
    return [(k[0], k[1], _num(v)) for k, v in acc.items()], skipped


# ---------------------------------------------------------------------------
# uniwork「匯出出勤資料」專用：打卡時間 → 工時
# 規則（使用者確認）：正常班 8:00~17:00（12:00~13:00 午休）＝8 小時；
#   早上 7 點前（6 點多）到＝早上加班 1 小時（來開門）；其餘提早到不算；
#   下班超過 17:00 的部分算加班，四捨五入到整小時。
# ---------------------------------------------------------------------------

BASE_HOURS = 8
NORMAL_END = 17 * 60
EARLY_BEFORE = 7 * 60


def _minutes(s):
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def compute_hours(in_s, out_s):
    """回傳 (工時或 None, 備註 list)。沒有上班或下班打卡 → None（還沒下班或漏打卡，不計）。"""
    notes = []
    t_in, t_out = _minutes(in_s), _minutes(out_s)
    if t_in is None or t_out is None:
        return None, notes
    if "補登" in str(out_s):
        notes.append("下班為系統補登")
    if t_out < t_in:
        notes.append("下班早於上班，請確認")
        return None, notes
    hours = BASE_HOURS
    if t_in < EARLY_BEFORE:
        hours += 1
        notes.append("早上加班 1 小時")
    if t_out > NORMAL_END:
        hours += int((t_out - NORMAL_END) / 60 + 0.5)  # 四捨五入到整小時
    return hours, notes


def is_uniwork_attendance(df):
    cols = {str(c) for c in df.columns}
    return {"員工編號", "上班打卡時間", "下班打卡時間", "日期"} <= cols


def parse_uniwork_attendance(df, workers, site_ot=None):
    """workers: [(工號, 姓名)]（代辦系統的移工名單）。先用工號對、對不到再用姓名對。
    回傳 (records, preview_rows, problems)。
    records=[(date_iso, 代辦系統工號, 工時)]；preview_rows 供畫面預覽；
    problems=[說明]（對不到的人、需要確認的列）。"""
    by_id = {w: (w, n) for w, n in workers}
    by_name = {n: (w, n) for w, n in workers}
    records, preview, problems, unknown = [], [], [], set()
    for _, r in df.iterrows():
        status = str(r.get("出勤狀態", "")).strip()
        if status in ("排休", "缺勤"):
            continue
        d = parse_date(r["日期"])
        if not d:
            continue
        site_id, name = str(r["員工編號"]).strip(), str(r.get("員工姓名", "")).strip()
        hit = by_id.get(site_id) or by_name.get(name)
        if not hit:
            unknown.add(f"{site_id} {name}")
            continue
        h, notes = compute_hours(r.get("上班打卡時間"), r.get("下班打卡時間"))
        if h is None:
            continue
        # 網站上顯示的加班（+nH）為準，不管打卡時間（例如中午加班打卡看不出來）
        so = (site_ot or {}).get((d.isoformat(), site_id))
        if so is not None:
            if abs((BASE_HOURS + so) - h) > 1e-9:
                notes.append(f"依網站加班 +{_num(so)}H（打卡推算 {_num(h)}）")
            h = BASE_HOURS + so
        if status not in ("正常", ""):
            notes.append(status)
        records.append((d.isoformat(), hit[0], h, str(r.get("上班打卡時間", "")).strip(),
                        str(r.get("下班打卡時間", "")).split("（")[0].strip()))
        preview.append({"日期": d.isoformat(), "工號": hit[0], "姓名": hit[1],
                        "上班": r.get("上班打卡時間", ""), "下班": r.get("下班打卡時間", ""),
                        "工時": h, "備註": "；".join(notes)})
        if notes and any(k in "".join(notes) for k in ("補登", "請確認", "遲到")):
            problems.append(f"{d.isoformat()} {hit[1]}：{'；'.join(notes)}")
    for u in sorted(unknown):
        problems.append(f"網站上的 {u} 不在移工名單內，已略過")
    return records, preview, problems
