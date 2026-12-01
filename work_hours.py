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
