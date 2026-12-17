"""
notice_vi.py
-------------------
把「某一天的派工」整理成【越南文＋中文對照】的通知，推到 Discord，
你再從 Discord 複製貼到 LINE 移工群組。移工一律用工號稱呼。

- 翻譯用 AI：優先 Gemini（免費額度，GEMINI_API_KEY），沒設才用 Claude（ANTHROPIC_API_KEY），一次把當天所有的字翻完；
  翻過的詞存到試算表「Glossary」分頁，下次直接用、前後一致；你在網站詞庫改過的(manual)永遠優先，AI 不會蓋掉。
- 每則內容：中文（工程師看）＋越南文（移工看）＋地點＋指派人。
- 手動：網站「每日派工總表」下方的「越南文派工通知」。
- 自動：GitHub Actions「vi_notice.yml」，由 cron-job.org 每天 17:20 觸發，預設發「明天」的派工。
  今天已經在網站手動發過同一天，就不會重複發。

命令列：python notice_vi.py [--day 2026-12-18] [--dry] [--force]
"""
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import data_store

TZ = ZoneInfo("Asia/Taipei")
DEFAULT_GEMINI = "gemini-4-hydrogen"
DEFAULT_CLAUDE = "claude-sonnet-5-5"
SHIFT_ORDER = ["上午", "下午", "加班"]
SHIFT_LABEL = {"上午": "Buổi sáng 上午", "下午": "Buổi chiều 下午", "加班": "Tăng ca 加班"}
ALL_DAY_LABEL = "Cả ngày 全天"
WEEKDAY_VI = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
WEEKDAY_ZH = ["一", "二", "三", "四", "五", "六", "日"]
_SPLIT = re.compile(r"[、,，/＋+]")
_CJK = re.compile(r"[一-鿿]")


def _secret(name, default=""):
    try:
        import streamlit as st
        if name in st.secrets:
            return str(st.secrets[name])
    except Exception:
        pass
    return os.environ.get(name, default)


def tomorrow():
    return datetime.now(TZ).date() + timedelta(days=1)


# ----------------------------------------------------------------- 資料
def collect(day):
    """{工號: [項目…]}：這一天每位移工被派到的事項。"""
    todos = {str(t["id"]): t for t in data_store.get_todos()}
    out = {}
    for d in data_store.get_dispatches():
        t = todos.get(str(d.get("todo_id")))
        try:
            s, e = date.fromisoformat(str(d["start_date"])), date.fromisoformat(str(d["end_date"]))
        except (ValueError, TypeError, KeyError):
            continue
        if t is None or not (s <= day <= e):
            continue
        item = {"shifts": data_store.split_shifts(d.get("shift", "")),
                "task": str(t.get("task", "")).strip(), "location": str(t.get("location", "")).strip(),
                "engineer": str(t.get("engineer", "")).strip(),
                "time": data_store.normalize_time(t.get("event_time", "")) if t.get("event_time") else ""}
        for w in data_store.split_workers(d.get("workers", "")):
            out.setdefault(data_store.worker_id_of(w), []).append(item)
    for lst in out.values():
        lst.sort(key=lambda it: min((SHIFT_ORDER.index(s) for s in it["shifts"]), default=-1))
    return out


def _terms_of(notices):
    """要翻譯的字串：[(中文, 種類)]，種類 task / place / name。"""
    seen, terms = set(), []
    def add(txt, kind):
        for piece in [txt] + [p.strip() for p in _SPLIT.split(txt)]:
            if piece and _CJK.search(piece) and piece not in seen:
                seen.add(piece)
                terms.append((piece, kind))
    for lst in notices.values():
        for it in lst:
            add(it["task"], "task"); add(it["location"], "place"); add(it["engineer"], "name")
    return terms


# ----------------------------------------------------------------- 翻譯
SYSTEM_PROMPT = (
    "你是台灣營造工地的中越翻譯。把工地派工指示的繁體中文翻成越南移工看得懂、準確、自然的越南文。\n"
    "規則：\n"
    "1. 讀者是在台灣營造工地工作的越南移工，用越南工人口語裡真的會說、看得懂的字，簡短直接；"
    "不要用書面或學術的難詞，不要加原文沒有的內容，也不要省略任何資訊。\n"
    "2. 數字、編號、英文縮寫、型號、單位原樣保留（例如 FDA、BOT、2F、B1、RC）。\n"
    "3. kind=task 是工作內容；kind=place 是地點(專有地名/工地名稱：能用通用越南文說法就用，否則保留原文並在後面不加解釋)；"
    "kind=name 是人名：給出漢越音(Hán-Việt)寫法，例如 林智捷 → Lâm Trí Tiệp。\n"
    "4. 含頓號的多項工作，逐項翻譯並用逗號連接。\n"
    "5. 「詞庫」是已確認的標準譯法，遇到相同或相關詞務必沿用。\n"
    "6. 現場補充：B5 是「B5類」，指營建混凝土再生碎塊(拆除混凝土破碎後的級配料)，不是型號，也不是紙張尺寸。\n"
    "7. 若你有 Google 搜尋工具：遇到不確定的台灣營造術語，先查證它的意思，再找越南工人實際會用的說法"
    "(可參考勞動部職安署的越語營造標示、越南營建中文詞彙)；查不到就用最通用、最容易懂的說法，絕對不要亂編。\n"
    "【嚴格禁止亂翻譯】這些指示會直接發給工人照著做，翻錯可能出工安與施工錯誤：\n"
    "A. 只准翻譯原文有的意思：不准猜測、不准補充、不准意譯成別的工作、不准省略。\n"
    "B. 沒有把握的詞（不確定意思、不確定越南工人怎麼說、可能有兩種以上解讀）一律回傳 \"UNSURE\"，由人工處理；寧可不翻，不可亂翻。\n"
    "C. 數字、數量、日期、英文代號與編號必須和原文完全一致，一個都不能少、不能改。\n"
    "D. 專有名詞(地名、工地名、單位名)不確定時，保留原文，不要自己創造越南文名稱。\n"
    "只輸出一個 JSON 物件：{\"中文原文\": \"越南文或UNSURE\", ...}，key 必須和輸入的 zh 完全一樣，不要任何其他文字。"
)


def _ask_ai(items, glossary_hint):
    """優先用 Gemini(有免費額度，GEMINI_API_KEY)；沒設才用 Claude(ANTHROPIC_API_KEY)。"""
    gkey, akey = _secret("GEMINI_API_KEY"), _secret("ANTHROPIC_API_KEY")
    if not gkey and not akey:
        raise RuntimeError("缺少 GEMINI_API_KEY（在 Streamlit Secrets 與 GitHub Actions Secrets 各設一份）")
    user = ("詞庫(已確認譯法)：\n" + json.dumps(glossary_hint, ensure_ascii=False) +
            "\n\n請翻譯：\n" + json.dumps([{"zh": z, "kind": k} for z, k in items], ensure_ascii=False))
    last = None
    for attempt in range(3):
        try:
            if gkey:
                model = _secret("GEMINI_MODEL", DEFAULT_GEMINI)
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                body = {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                        "contents": [{"role": "user", "parts": [{"text": user}]}],
                        "generationConfig": {"temperature": 0, "maxOutputTokens": 8192}}
                hdr = {"x-goog-api-key": gkey, "content-type": "application/json"}
                # 先開 Google 搜尋讓 Gemini 查證術語；免費額度不支援或出錯時，自動退回不搜尋(JSON 模式)
                r = requests.post(url, headers=hdr, timeout=120, json={**body, "tools": [{"google_search": {}}]})
                if r.status_code >= 400:
                    print(f"Gemini 搜尋查證不可用({r.status_code})，改用不搜尋模式")
                    body["generationConfig"]["responseMimeType"] = "application/json"
                    r = requests.post(url, headers=hdr, timeout=90, json=body)
                if r.status_code >= 400:
                    raise RuntimeError(f"Gemini API {r.status_code}: {r.text[:200]}")
                parts = r.json()["candidates"][0]["content"]["parts"]
                text = "".join(x.get("text", "") for x in parts if not x.get("thought"))
            else:
                r = requests.post("https://api.anthropic.com/v1/messages", timeout=90,
                    headers={"x-api-key": akey, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                    json={"model": _secret("ANTHROPIC_MODEL", DEFAULT_CLAUDE), "max_tokens": 4096, "temperature": 0,
                          "system": SYSTEM_PROMPT, "messages": [{"role": "user", "content": user}]})
                if r.status_code >= 400:
                    raise RuntimeError(f"Claude API {r.status_code}: {r.text[:200]}")
                text = "".join(b.get("text", "") for b in r.json().get("content", []))
            m = re.search(r"\{.*\}", text, re.S)
            return json.loads(m.group(0))
        except Exception as e:
            last = e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"AI 翻譯失敗：{last}")


UNSURE = []   # 這次 AI 沒把握、沒翻的詞(不會存進詞庫)


def _valid_translation(zh, vi):
    """擋掉不可靠的翻譯：空白、UNSURE、還夾著中文字、數字或英文代號和原文對不上。"""
    if not vi or vi.upper() == "UNSURE" or _CJK.search(vi):
        return False
    if sorted(re.findall(r"\d+", zh)) != sorted(re.findall(r"\d+", vi)):
        return False
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9\-]*", zh):
        if tok.lower() not in vi.lower():
            return False
    return True


def translate(notices):
    """回傳 ({中文: 越南文}, [這次新用 AI 翻的詞])。詞庫有的直接用，其餘一次丟給 Claude。"""
    gl = {str(r["zh"]).strip(): str(r["vi"]).strip() for r in data_store.get_glossary() if str(r.get("zh", "")).strip()}
    try:   # 第一次：把種子詞庫(常用工地用語＋現場常見派工事項)寫進試算表；已有的不蓋
        from glossary_seed import SEED
        missing = {z: v for z, v in SEED.items() if z not in gl}
        if missing:
            data_store.add_glossary_ai(missing, source="seed")
            gl.update(missing)
    except Exception as e:
        print(f"種子詞庫寫入略過：{e}")
    terms = _terms_of(notices)
    todo = [(z, k) for z, k in terms if z not in gl]
    new = []
    unsure = []
    if todo:
        hint = dict(list(gl.items())[:150])
        got = _ask_ai(todo, hint)
        pairs = {}
        for z, _k in todo:
            v = str(got.get(z, "")).strip()
            if not _valid_translation(z, v):
                unsure.append(z)
            else:
                pairs[z] = v
        if pairs:
            data_store.add_glossary_ai(pairs)
            gl.update(pairs)
            new = list(pairs)
    UNSURE.clear()
    UNSURE.extend(unsure)
    return gl, new


def _tr(gl, text):
    text = str(text or "").strip()
    if not text:
        return ""
    if text in gl:
        return gl[text]
    pieces = [p.strip() for p in _SPLIT.split(text) if p.strip()]
    if len(pieces) > 1:
        return ", ".join(gl.get(p) or f"⚠[CHƯA DỊCH 未翻: {p}]" for p in pieces)
    return f"⚠[CHƯA DỊCH 未翻: {text}]" if _CJK.search(text) else text


# ----------------------------------------------------------------- 排版
def _sort_key(wid):
    m = re.match(r"^(\d+)", wid)
    return (0, int(m.group(1)), wid) if m else (1, 0, wid)


def _cap(s):
    return s[:1].upper() + s[1:]


def build(day, layout="worker"):
    """回傳 (標題, [一段一段], 新機器翻譯的詞)。
    layout="worker"（預設，給移工看）：一位移工一段——「我是幾號、今天做什麼」，同一人的所有工作列在一起。
    layout="job"（給工程師看）：依工作分組，同一件事的工號併在一起。"""
    notices = collect(day)
    head = (f"📋 PHÂN CÔNG NGÀY {day.day:02d}/{day.month:02d} ({WEEKDAY_VI[day.weekday()]})\n"
            f"   派工 {day.month}/{day.day}（週{WEEKDAY_ZH[day.weekday()]}）")
    if not notices:
        return head, [], []
    gl, new = translate(notices)

    def job_lines(it, num, indent):
        when = " + ".join(SHIFT_LABEL[s] for s in it["shifts"]) or ALL_DAY_LABEL
        if it["time"]:
            when += f" ⏰ {it['time']}"
        pad = " " * indent
        lines = [f"{num}{_cap(_tr(gl, it['task']))}", f"{pad}中: {it['task']}", f"{pad}🕐 {when}"]
        if it["location"]:
            loc = _tr(gl, it["location"])
            lines.append(f"{pad}📍 {loc}" if loc == it["location"] else f"{pad}📍 {loc} / {it['location']}")
        if it["engineer"]:
            lines.append(f"{pad}👤 Giao việc 指派: {_tr(gl, it['engineer'])} / {it['engineer']}")
        return lines

    blocks = []
    if layout == "job":
        jobs = {}
        for wid, lst in notices.items():
            for it in lst:
                key = (it["task"], tuple(it["shifts"]), it["location"], it["time"], it["engineer"])
                jobs.setdefault(key, {"it": it, "workers": []})["workers"].append(wid)
        def jkey(k):
            return (min((SHIFT_ORDER.index(x) for x in k[1]), default=-1), k[0])
        for i, key in enumerate(sorted(jobs, key=jkey), 1):
            lines = job_lines(jobs[key]["it"], f"{i}. ", 3)
            lines.insert(3, f"   👷 Số 工號: {', '.join(sorted(jobs[key]['workers'], key=_sort_key))}")
            blocks.append("\n".join(lines))
        return head, blocks, new

    for wid in sorted(notices, key=_sort_key):
        lst = notices[wid]
        lines = [f"▶ Số 工號 {wid}"]
        for i, it in enumerate(lst, 1):
            lines.extend(job_lines(it, f" {i}) ", 4))
        blocks.append("\n".join(lines))
    return head, blocks, new


def chunk(head, blocks, limit=1800):
    """Discord 單則上限 2000 字：依移工分段；每則外面包 ``` 方便一鍵複製。"""
    msgs, cur = [], head
    for b in blocks:
        if len(cur) + len(b) + 2 > limit and cur != head:
            msgs.append(cur)
            cur = ""
        cur = (cur + "\n\n" + b) if cur else b
    msgs.append(cur)
    return msgs


# ----------------------------------------------------------------- 推播
def send_discord(day, msgs, new_terms, nothing=False):
    from discord_notify import send_discord_message
    label = f"{day.month}/{day.day}（週{WEEKDAY_ZH[day.weekday()]}）"
    if nothing:
        send_discord_message(f"📣 {label} 沒有派工資料，不需要發越南文通知。")
        return
    intro = f"📣 {label} 越南文派工通知（中越對照），共 {len(msgs)} 則，請照順序複製貼到 LINE 群組："
    if UNSURE:
        intro += "\n⛔ AI 沒把握、沒有翻的詞（訊息裡標 ⚠ 未翻，請到網站詞庫補上後重新發送，不要直接貼給工人）：" + "、".join(UNSURE[:15])
    if new_terms:
        intro += "\n🆕 這次新翻的詞（請到網站詞庫確認）：" + "、".join(new_terms[:15])
    send_discord_message(intro)
    for m in msgs:
        time.sleep(1.2)
        send_discord_message("```\n" + m + "\n```")


def mark_sent(day):
    data_store.set_sync_state(vi_notice_day=day.isoformat(),
                              vi_notice_sent_at=datetime.now(TZ).strftime("%Y-%m-%d %H:%M"))


def already_sent(day):
    return data_store.get_sync_state().get("vi_notice_day", "") == day.isoformat()


def run(day, dry=False, force=False):
    if not dry and not force and already_sent(day):
        print(f"{day} 已經發過了，略過（要重發請加 --force）")
        return 0
    head, blocks, new = build(day)
    if dry:
        print(head)
        for b in blocks:
            print("\n" + b)
        return len(blocks)
    if not blocks:
        send_discord(day, [], [], nothing=True)
        return 0
    msgs = chunk(head, blocks)
    send_discord(day, msgs, new)
    mark_sent(day)
    return len(msgs)


if __name__ == "__main__":
    a = sys.argv[1:]
    d = date.fromisoformat(a[a.index("--day") + 1]) if "--day" in a else tomorrow()
    n = run(d, dry="--dry" in a, force="--force" in a)
    print(f"完成：{d}，{n} 則")
