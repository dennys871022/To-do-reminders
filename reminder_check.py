"""
reminder_check.py
-------------------
【改版：用時間決定內容，不再用緊急程度決定頻率】

- 08:00：完整晨報。分兩段——① 今天已有派工的事項（不分緊急程度，顯示對應移工）
  ② 其餘未派工事項，依非常緊急／緊急／一般分類列出
- 13:30：只列「非常緊急」的事項，當天再提醒一次最急的
- 17:00：完整晚報，內容格式跟 08:00 相同，收工前再看一次全貌，方便安排隔天派工

已完成、或超過 30 天到期的事項不列入（超過 30 天的太早，還不用管）。
晚上 19:00 ～ 早上 07:00 為安靜時段不發送。

這支腳本現在搭配外部排程服務（例如 cron-job.org）在台灣時間 08:00／13:30／17:00
準時呼叫 GitHub 的 workflow_dispatch 來觸發，不再依賴 GitHub 自己的 schedule
（已證實常被節流、不準時）。MAX_LATE_HOURS 只是留一點緩衝，應付外部服務偶爾的
極小延遲，不是主要的準時機制。

【測試用】環境變數 FORCE_SEND=true（GitHub Actions 手動執行時勾選 force）：
忽略時段，立刻發送完整報告，訊息開頭標示【測試】。
"""

import os
from datetime import datetime, timedelta, timezone, date as date_cls
from zoneinfo import ZoneInfo

import data_store
import urgency
from discord_notify import send_discord_message

TZ = ZoneInfo("Asia/Taipei")

# 三個固定時段（台灣時間）
TIME_SLOTS = [(8, 0), (13, 30), (17, 0)]

# 時段過了之後，最晚還願意算數的緩衝時間（外部排程服務應該都很準，這裡抓小一點）
MAX_LATE_HOURS = 2

# 安靜時段（台灣時間）：這段時間不發送
QUIET_START_HOUR = 19
QUIET_END_HOUR = 7

# 你的 Streamlit App 網址，附在訊息下方
APP_URL = "https://to-do-reminders-kcltnn6fycdrcr2pd5t4rh.streamlit.app/"


def _is_completed(todo):
    return str(todo.get("completed", "")).strip().upper() == "TRUE"


def _current_slot(now_local):
    """回傳現在對應到的那個時段（datetime），在任何時段的 MAX_LATE_HOURS 內才算數；
    都不符合就回傳 None。"""
    candidates = []
    for h, m in TIME_SLOTS:
        s = now_local.replace(hour=h, minute=m, second=0, microsecond=0)
        if s <= now_local and (now_local - s) <= timedelta(hours=MAX_LATE_HOURS):
            candidates.append(s)
    return max(candidates) if candidates else None


def _today_workers(todo_id, today):
    return _workers_on(todo_id, today)


def _workers_on(todo_id, day):
    """這筆事項「那一天」有效的派工紀錄裡，指派了哪些移工（跨好幾筆派工紀錄會合併去重）。"""
    today = day
    workers = set()
    for d in data_store.get_effective_dispatches_for_todo(todo_id):
        try:
            ds = date_cls.fromisoformat(d["start_date"])
            de = date_cls.fromisoformat(d["end_date"])
        except (ValueError, TypeError):
            continue
        if ds <= today <= de:
            workers.update(data_store.split_workers(d.get("workers", "")))
    return workers


def _day_recs(todo_id, day):
    out = []
    for d in data_store.get_effective_dispatches_for_todo(todo_id):
        try:
            if date_cls.fromisoformat(d["start_date"]) <= day <= date_cls.fromisoformat(d["end_date"]):
                out.append(d)
        except (ValueError, TypeError):
            continue
    return out


def _fmt_workers_day(todo_id, day, workers):
    """移工名單，有指定時段的在名字後面加（下午、加班）；只要有一筆是整天就不加。"""
    recs = _day_recs(todo_id, day)
    out = []
    for w in sorted(workers):
        mine = [d for d in recs if w in data_store.split_workers(d.get("workers", ""))]
        if mine and all(data_store.split_shifts(d.get("shift", "")) for d in mine):
            union = {x for d in mine for x in data_store.split_shifts(d["shift"])}
            out.append(w + data_store.shift_suffix(data_store.join_shifts(union)))
        else:
            out.append(w)
    return out


def _task_label_day(t, day):
    """全部派工都有指定時段時，事項名稱顯示成『下午FDA借工、加班FDA借工』；否則維持原名。"""
    recs = _day_recs(t["id"], day)
    if recs and all(data_store.split_shifts(d.get("shift", "")) for d in recs):
        union = {x for d in recs for x in data_store.split_shifts(d["shift"])}
        return data_store.shift_task_label(t["task"], data_store.join_shifts(union))
    return t["task"]


def _item_lines(t, tier, icon, workers, today=None):
    date_range = t["start_date"]
    if t["start_date"] != t["end_date"]:
        date_range += f"~{t['end_date']}"

    title = f"{icon} **{_task_label_day(t, today) if today else t['task']}**"
    if tier:
        title += f"　［{tier}］"
        late = urgency.overdue_days(t.get("end_date"), today) if today else 0
        if late:
            title += f"　⏰ 已逾期 {late} 天"
    lines = [title]

    meta = f"　🏗️ {t['work_item']}／{t['type']}"
    if t.get("location"):
        meta += f"　📍 {t['location']}"
    lines.append(meta)
    lines.append(f"　📅 期限：{date_range}")

    if workers:
        names = _fmt_workers_day(t["id"], today, workers) if today else sorted(workers)
        lines.append(f"　👷 今日移工：{'、'.join(names)}")

    return lines


def _build_tomorrow_section(active_todos, today):
    """17:00 晚報用：明天預計派工的事項與移工，以及明天期間內但還沒排人的事項。"""
    tomorrow = today + timedelta(days=1)
    t_s = str(tomorrow)
    planned, unassigned = [], []
    for t in active_todos:
        if data_store.is_remind_only(t):
            continue
        if not (t.get("start_date", "") <= t_s <= t.get("end_date", "")):
            continue
        ws = _workers_on(t["id"], tomorrow)
        (planned if ws else unassigned).append((t, ws))
    lines = ["", f"🗓️ **明日（{tomorrow.month}/{tomorrow.day}）預計派工**"]
    if planned:
        for t, ws in planned:
            lines.append(f"　・{_task_label_day(t, tomorrow)}（{t['work_item']}）：{'、'.join(_fmt_workers_day(t['id'], tomorrow, ws))}")
    else:
        lines.append("　目前還沒有排任何人")
    if unassigned:
        lines.append("　⚠️ 明天期間內、尚未排人：" + "、".join(t["task"] for t, _ in unassigned))
    try:
        absent = data_store.absent_workers_on(data_store.get_absences(), t_s, t_s)
    except Exception:
        absent = {}
    if absent:
        lines.append("　🏖️ 明日休假：" + "、".join(sorted(absent)))
        clash = sorted({w for _, ws in planned for w in ws if w in absent})
        if clash:
            lines.append("　⚠️ 明日已排班但登記休假，請換人：" + "、".join(clash))
    return lines


def _reminder_items(active_todos, today, remind_days=(0, 1)):
    """「僅提醒」事項（開會等）：以結束日期為事件日，回傳 [(第幾天後, 事項)]，依日期、時間排序。
    08:00 晨報只帶「今天」，17:00 晚報只帶「明天」（所以是前一天晚上＋當天早上各提醒一次）。"""
    wanted = {str(today + timedelta(days=d)): d for d in remind_days}
    out = []
    for t in active_todos:
        if data_store.is_remind_only(t) and t.get("end_date") in wanted:
            out.append((wanted[t["end_date"]], t))
    out.sort(key=lambda x: (x[0], x[1].get("event_time") or "99:99"))
    return out


DAY_WORDS = {0: "今天", 1: "明天"}


def _reminder_line(day_offset, t, prefix="　"):
    when = DAY_WORDS.get(day_offset, "")
    tm = t.get("event_time") or ""
    head = f"{prefix}{when}{(' ' + tm) if tm else ''}　**{t['task']}**".replace("　　", "　")
    extra = []
    if t.get("location"):
        extra.append(f"📍 {t['location']}")
    if t.get("engineer"):
        extra.append(f"👤 {t['engineer']}")
    return head + (("　" + "　".join(extra)) if extra else "")


def _build_full_report(active_todos, today, test_mode=False, include_tomorrow=False, remind_days=(0, 1)):
    """08:00／17:00 用的完整報告：今日派工段落 + 依緊急程度的未派工段落 + 會議／行政提醒。"""
    reminders = _reminder_items(active_todos, today, remind_days)
    active_todos = [t for t in active_todos if not data_store.is_remind_only(t)]
    dispatched = []  # (tier, todo, workers)
    pending_by_tier = {tier: [] for tier in urgency.TIER_ORDER}

    for t in active_todos:
        tier = urgency.classify_tier(t.get("end_date"), today)
        workers = _today_workers(t["id"], today)
        if workers:
            dispatched.append((tier, t, workers))
        elif tier:
            pending_by_tier[tier].append(t)

    total = len(dispatched) + sum(len(v) for v in pending_by_tier.values()) + len(reminders)
    head = "【測試】" if test_mode else ""
    lines = [f"{head}**【代辦提醒】共 {total} 筆事項需要注意**"]

    if reminders:
        lines.append("")
        lines.append("📣 **會議／行政提醒**")
        for d, t in reminders:
            lines.append(_reminder_line(d, t))

    try:
        absent_today = data_store.absent_workers_on(data_store.get_absences(), str(today), str(today))
    except Exception as e:  # 休假資料讀不到不影響晨報
        print(f"讀取休假登記失敗（略過）：{e}")
        absent_today = {}
    if absent_today:
        lines.append("")
        lines.append("🏖️ **今日休假／回國：** " + "、".join(sorted(absent_today)))
        clash = sorted({w for _, _, ws in dispatched for w in ws if w in absent_today})
        if clash:
            lines.append("⚠️ 以下移工今日已被排班但登記休假，請換人：" + "、".join(clash))

    if dispatched:
        dispatched.sort(
            key=lambda x: urgency.TIER_ORDER.index(x[0]) if x[0] in urgency.TIER_ORDER else len(urgency.TIER_ORDER)
        )
        lines.append("")
        lines.append("📌 **今日派工項目**")
        for tier, t, workers in dispatched:
            icon = urgency.TIER_ICONS.get(tier, "⚪") if tier else "⚪"
            lines.append("")
            lines.extend(_item_lines(t, tier, icon, workers, today))

    if any(pending_by_tier.values()):
        lines.append("")
        lines.append("⏰ **依緊急程度（尚未安排移工）**")
        for tier in urgency.TIER_ORDER:
            for t in pending_by_tier[tier]:
                lines.append("")
                lines.extend(_item_lines(t, tier, urgency.TIER_ICONS.get(tier, "⚪"), None, today))

    if include_tomorrow:
        lines.extend(_build_tomorrow_section(active_todos, today))

    return total, "\n".join(lines)


def _report_images(active_todos, today, report_type, remind_days=(0, 1)):
    """這份報告涵蓋的事項裡，有上傳圖說的，依「提醒 > 今日派工 > 緊急程度」排序後回傳 [(標題, 網址)]。"""
    ranked = []
    if report_type != "urgent_only":
        for d, t in _reminder_items(active_todos, today, remind_days):
            url = (t.get("image_url") or "").strip()
            if url:
                ranked.append((-1, d, t["task"], url))
    for t in active_todos:
        if data_store.is_remind_only(t):
            continue
        url = (t.get("image_url") or "").strip()
        if not url:
            continue
        tier = urgency.classify_tier(t.get("end_date"), today)
        has_workers = bool(_workers_on(t["id"], today))
        if report_type == "urgent_only":
            if tier != "非常緊急":
                continue
        elif not (has_workers or tier):
            continue
        order = urgency.TIER_ORDER.index(tier) if tier in urgency.TIER_ORDER else len(urgency.TIER_ORDER)
        ranked.append((0 if has_workers else 1, order, t["task"], url))
    ranked.sort(key=lambda x: (x[0], x[1]))
    return [(task, url) for _, _, task, url in ranked]


def _build_urgent_only_text(active_todos, today, test_mode=False):
    """13:30 用的簡短提醒：只列「非常緊急」的事項。"""
    items = []
    for t in active_todos:
        if data_store.is_remind_only(t):
            continue
        tier = urgency.classify_tier(t.get("end_date"), today)
        if tier == "非常緊急":
            items.append((t, _today_workers(t["id"], today)))

    head = "【測試】" if test_mode else ""
    lines = [f"{head}**【午間提醒】非常緊急事項共 {len(items)} 筆**"]
    for t, workers in items:
        lines.append("")
        lines.extend(_item_lines(t, "非常緊急", "🔴", workers, today))

    return len(items), "\n".join(lines)


def _send_vi_notice(today):
    """17:00 晚報之後，順便把「明天」的派工翻成越南文(中越對照)推到 Discord。
    任何錯誤都只印出來、不影響上面的晚報；今天已在網站手動發過同一天就不重複。"""
    try:
        import notice_vi
        day = today + timedelta(days=1)
        n = notice_vi.run(day)
        print(f"[越南文派工通知] {day}：{n} 則")
    except Exception as e:
        print(f"[越南文派工通知] 失敗（不影響晚報）：{e}")
        try:
            send_discord_message(f"⚠ 越南文派工通知產生失敗：{str(e)[:300]}")
        except Exception:
            pass


def run(now_utc, force=False):
    now_local = now_utc.astimezone(TZ)
    today = now_local.date()
    print(f"[執行時間] 台灣時間 {now_local:%Y-%m-%d %H:%M}　強制測試模式：{force}")

    include_tomorrow = False
    remind_days = (0, 1)
    vi_after = False
    if force:
        report_type = "full"
        include_tomorrow = True
    else:
        in_quiet = now_local.hour >= QUIET_START_HOUR or now_local.hour < QUIET_END_HOUR
        if in_quiet:
            print(f"目前是安靜時段（{QUIET_START_HOUR}:00～{QUIET_END_HOUR}:00），不發送。")
            return

        slot = _current_slot(now_local)
        if slot is None:
            print("目前不在任何提醒時段附近（08:00／13:30／17:00），不發送。")
            return
        slot_label = f"{slot.hour:02d}:{slot.minute:02d}"
        print(f"[對應時段] {slot_label}")
        report_type = "urgent_only" if slot_label == "13:30" else "full"
        include_tomorrow = slot.hour >= 12  # 17:00 晚報加上明日預告
        vi_after = slot_label == "17:00"   # 只有 17:00 晚報之後才發明天的越南文派工通知（13:30 午間提醒不發）
        remind_days = (1,) if slot.hour >= 12 else (0,)  # 僅提醒事項：前一天 17:00 提醒「明天」、當天 08:00 提醒「今天」

    todos = data_store.get_todos()
    active_todos = [t for t in todos if not _is_completed(t)]
    print(f"[資料] 共 {len(todos)} 筆代辦事項，{len(active_todos)} 筆進行中")

    if report_type == "full":
        total, text = _build_full_report(active_todos, today, test_mode=force, include_tomorrow=include_tomorrow,
                                         remind_days=remind_days)
    else:
        total, text = _build_urgent_only_text(active_todos, today, test_mode=force)

    print(f"[判斷結果] 本次報告涵蓋 {total} 筆事項")
    if total == 0:
        print("目前沒有需要提醒的事項。")
        if vi_after:
            _send_vi_notice(today)
        return

    try:
        images = _report_images(active_todos, today, report_type, remind_days)
        print(f"[圖說] 報告內有 {len(images)} 張圖（最多顯示 9 張）")
        send_discord_message(text, button_label="📋 開啟代辦系統", button_url=APP_URL, images=images)
    except Exception as e:
        print(f"推播失敗，Discord 訊息沒有送出：{e}")
        raise SystemExit(1)  # 讓 workflow 顯示紅色失敗，方便及早發現

    print(f"已推播 1 則訊息（涵蓋 {total} 筆事項）。")
    if vi_after:
        _send_vi_notice(today)

    # 注意：這裡刻意不再逐筆更新 last_reminder_at。新的提醒模型是「時間到就發當下的快照」，
    # 完全不看這個欄位；逐筆更新會讓每筆事項多打 1～3 次 Google API（30 筆事項就是近百次寫入），
    # 容易撞到頻率限制，還會拖慢同一時間打開 App 的使用者。


def pre_event_candidates(active_todos, now_local, interval_min=30):
    """開始前約一小時要提醒的「僅提醒」事項。排程每 interval_min 分鐘跑一次，
    視窗寬度剛好等於排程間隔：[60 - 間隔/2, 60 + 間隔/2) 分鐘前，所以每個事件剛好被某一次執行抓到、不會重複也不會漏。
    回傳 [(距開始幾分鐘, 事項)]。"""
    lo, hi = 60 - interval_min / 2, 60 + interval_min / 2
    out = []
    for t in active_todos:
        if not data_store.is_remind_only(t) or t.get("end_date") != str(now_local.date()):
            continue
        tm = data_store.normalize_time(t.get("event_time"))
        if not tm:
            continue
        h, m = int(tm[:2]), int(tm[3:])
        start = now_local.replace(hour=h, minute=m, second=0, microsecond=0)
        mins = (start - now_local).total_seconds() / 60
        if lo <= mins < hi:
            out.append((round(mins), t))
    return out


def run_pre_event(now_utc, force=False, interval_min=30):
    """「會前一小時」提醒：由 cron-job.org 每 30 分鐘觸發一次（見 pre_event.yml）。沒有符合的事項就什麼都不發。"""
    now_local = now_utc.astimezone(TZ)
    print(f"[會前提醒] 台灣時間 {now_local:%Y-%m-%d %H:%M}　間隔 {interval_min} 分鐘")
    if now_local.hour >= QUIET_START_HOUR or now_local.hour < QUIET_END_HOUR:
        print("目前是安靜時段，不發送。")
        return
    todos = data_store.get_todos()
    active = [t for t in todos if not _is_completed(t)]
    hits = pre_event_candidates(active, now_local, interval_min)
    if not hits:
        print("沒有即將開始的提醒事項。")
        return
    lines = ["⏰ **即將開始**"]
    for mins, t in hits:
        lines.append("")
        lines.append(f"　約 {mins} 分鐘後（{t['event_time']}）　**{t['task']}**")
        if t.get("location"):
            lines.append(f"　📍 {t['location']}")
        if t.get("engineer"):
            lines.append(f"　👤 {t['engineer']}")
    images = [(t["task"], t["image_url"]) for _, t in hits if (t.get("image_url") or "").strip()]
    try:
        send_discord_message("\n".join(lines), button_label="📋 開啟代辦系統", button_url=APP_URL, images=images)
    except Exception as e:
        print(f"推播失敗，Discord 訊息沒有送出：{e}")
        raise SystemExit(1)
    print(f"已推播 1 則會前提醒（{len(hits)} 筆）。")


def main():
    import sys
    if "--pre-event" in sys.argv:
        interval = int(os.environ.get("PRE_EVENT_INTERVAL_MIN", "30") or 30)
        run_pre_event(datetime.now(timezone.utc), interval_min=interval)
        return
    force = os.environ.get("FORCE_SEND", "").strip().lower() == "true"
    run(datetime.now(timezone.utc), force=force)


if __name__ == "__main__":
    main()
