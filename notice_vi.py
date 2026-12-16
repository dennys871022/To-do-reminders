"""把某一天的派工，整理成越南文通知（給移工群組看）。
資料來源：代辦事項(Todos) + 派工紀錄(Dispatches)。移工一律用工號稱呼，不放姓名。
詞庫放在試算表「Glossary」：人工填的優先；沒有的詞用機器翻譯並標成 auto，讓管理者在網站上確認。"""
import json
import re
import urllib.parse
import urllib.request
from datetime import date

import data_store

SHIFT_VI = {"上午": "Buổi sáng", "下午": "Buổi chiều", "加班": "Tăng ca"}
ALL_DAY_VI = "Cả ngày"
WEEKDAY_VI = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
_SPLIT = re.compile(r"[、,，/＋+]")
_HAS_CJK = re.compile(r"[一-鿿]")


def _glossary_map():
    return {str(r.get("zh", "")).strip(): str(r.get("vi", "")).strip()
            for r in data_store.get_glossary() if str(r.get("zh", "")).strip()}


def _machine_translate(text):
    """免金鑰的機器翻譯(中→越)。失敗回傳 None，不影響其他流程。"""
    try:
        url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=zh-TW&tl=vi&dt=t&q="
               + urllib.parse.quote(text))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        data = json.loads(urllib.request.urlopen(req, timeout=10).read().decode("utf-8"))
        out = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
        return out or None
    except Exception:
        return None


def translate(zh, gmap, save=True, machine=True):
    """一個詞→越南文。順序：整串詞庫 → 依「、」拆開逐段詞庫 → 機器翻譯(存成 auto)。
    沒有任何中文字的內容(英文、數字、代號)原樣回傳。"""
    zh = str(zh or "").strip()
    if not zh:
        return ""
    if zh in gmap:
        return gmap[zh]
    if not _HAS_CJK.search(zh):
        return zh
    pieces = [p.strip() for p in _SPLIT.split(zh) if p.strip()]
    if len(pieces) > 1:
        return ", ".join(translate(p, gmap, save, machine) for p in pieces)
    if machine:
        vi = _machine_translate(zh)
        if vi:
            gmap[zh] = vi
            if save:
                try:
                    data_store.upsert_glossary(zh, vi, "auto")
                except Exception:
                    pass
            return vi
    return zh


def collect(day):
    """{工號: [項目, ...]}：這一天每位移工被派到的事項。項目=dict(shifts, task, location, engineer, time)。"""
    todos = {t["id"]: t for t in data_store.get_todos()}
    out = {}
    for d in data_store.get_dispatches():
        t = todos.get(d["todo_id"])
        try:
            s, e = date.fromisoformat(d["start_date"]), date.fromisoformat(d["end_date"])
        except (ValueError, TypeError):
            continue
        if t is None or not (s <= day <= e):
            continue
        item = {"shifts": data_store.split_shifts(d.get("shift", "")), "task": t.get("task", ""),
                "location": t.get("location", ""), "engineer": t.get("engineer", ""),
                "time": t.get("event_time", "")}
        for w in data_store.split_workers(d.get("workers", "")):
            out.setdefault(data_store.worker_id_of(w), []).append(item)
    order = {k: i for i, k in enumerate(data_store.SHIFT_OPTIONS)}
    for lst in out.values():
        lst.sort(key=lambda it: min((order[s] for s in it["shifts"]), default=-1))
    return out


def _sort_key(worker_id):
    m = re.match(r"^(\d+)", worker_id)
    return (0, int(m.group(1)), worker_id) if m else (1, 0, worker_id)


def build(day, machine=True, save=True):
    """回傳 (訊息文字清單, 本次新機器翻譯的詞清單)。單則上限約 4500 字，超過會自動分成多則。"""
    gmap = _glossary_map()
    before = set(gmap)
    notices = collect(day)
    head = f"📋 PHÂN CÔNG NGÀY {day.day:02d}/{day.month:02d} ({WEEKDAY_VI[day.weekday()]})"
    if not notices:
        return [head + "\n\nKhông có phân công."], []
    blocks = []
    for wid in sorted(notices, key=_sort_key):
        lines = [f"▶ Số {wid}"]
        for it in notices[wid]:
            when = " + ".join(SHIFT_VI[s] for s in it["shifts"]) or ALL_DAY_VI
            lines.append(f"• {when}: {translate(it['task'], gmap, save, machine)}")
            extra = []
            if it["location"]:
                extra.append(f"📍 {translate(it['location'], gmap, save, machine)}")
            if it["time"]:
                extra.append(f"🕖 {it['time']}")
            if it["engineer"]:
                extra.append(f"👤 Giao việc: {translate(it['engineer'], gmap, False, False)}")
            if extra:
                lines.append("   " + "  ".join(extra))
        blocks.append("\n".join(lines))
    messages, cur = [], head
    for b in blocks:
        if len(cur) + len(b) + 2 > 4500:
            messages.append(cur)
            cur = head + " (tiếp)"
        cur += "\n\n" + b
    messages.append(cur)
    return messages, sorted(set(gmap) - before)
