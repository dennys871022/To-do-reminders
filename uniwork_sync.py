"""每天自動：從 uniwork 匯出「昨天所在月份」的出勤資料 → 算工時 → 寫進 Google 試算表 WorkHours。
給 GitHub Actions 用（uniwork_sync.yml）。帳密／試算表金鑰都從環境變數（GitHub Secrets）來。
安全：下載檔只放在執行主機的暫存資料夾、用完即刪；輸出只印「筆數」，不印任何姓名或工時，
因為這個 repo 是公開的，Actions 日誌誰都看得到。"""
import os
import shutil
import sys
import traceback
from datetime import date, datetime, timedelta, timezone

import pandas as pd

# 這支程式不在 Streamlit 裡執行：先擋掉 streamlit 模組，data_store 會自動改用不含快取的版本，
# 這樣不會有一大堆「missing ScriptRunContext／No runtime found」警告，啟動也更快。
sys.modules["streamlit"] = None

import data_store
import uniwork_export
import work_hours

TZ = timezone(timedelta(hours=8))
SYNC_TMP_DIR = "uniwork_sync_tmp"   # 和手動匯出的 uniwork_export_out 分開，避免互相刪到


def _load_local_settings():
    """在 Windows 電腦上執行時沒有 GitHub Secrets，改讀同資料夾的檔案（環境變數優先）：
      1. secrets.txt：直接貼上 Streamlit Secrets 整段即可，程式自己轉換（需要 Python 3.11 以上）
      2. 或 google_key.json（服務帳號金鑰）、sheet_id.txt（試算表 ID）、discord_webhook.txt（選填，失敗通知）"""
    here = os.path.dirname(os.path.abspath(__file__))

    def path(name):
        return os.path.join(here, name)

    sp = path("secrets.txt")
    if os.path.exists(sp):
        try:
            import json
            import tomllib
            with open(sp, "rb") as f:
                data = tomllib.load(f)
            if data.get("gcp_service_account") and not os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON"):
                os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"] = json.dumps(dict(data["gcp_service_account"]))
            for key in ("GOOGLE_SHEET_ID", "DISCORD_WEBHOOK_URL"):
                if data.get(key) and not os.environ.get(key):
                    os.environ[key] = str(data[key]).strip()
        except Exception as e:
            print(f"secrets.txt 讀取失敗（{type(e).__name__}），改用 google_key.json／sheet_id.txt")
    for env, fname in (("GOOGLE_SERVICE_ACCOUNT_JSON", "google_key.json"),
                       ("GOOGLE_SHEET_ID", "sheet_id.txt"),
                       ("DISCORD_WEBHOOK_URL", "discord_webhook.txt")):
        if not os.environ.get(env) and os.path.exists(path(fname)):
            with open(path(fname), encoding="utf-8") as f:
                os.environ[env] = f.read().strip()


def _discord(text):
    """傳到 Discord（沒設定 webhook 就略過；失敗不影響同步）。"""
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        return
    try:
        import requests
        requests.post(url, json={"content": text[:1900], "allowed_mentions": {"parse": []}}, timeout=15)
    except Exception:
        pass


def _notify_failure(msg):
    _discord(f"⚠️ uniwork 工時自動同步失敗：{msg}")


def months_to_sync(today, manual=False):
    """每個月前 5 天（現場常在月初補上個月底的打卡／加班）要同時抓上個月與當月；其餘只抓當月。
    網頁上按「立即同步」（manual=True）時，不管幾號都固定連上個月一起抓，方便補修正過的舊資料。"""
    cur = today.strftime("%Y-%m")
    if today.day <= 5 or manual:
        prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        return [prev, cur]
    return [cur]


def months_in_range(date_from, date_to):
    """區間（date 物件）涉及的月份清單，例如 11/20～12/05 → ['2026-11', '2026-12']。"""
    out, d = [], date_from.replace(day=1)
    while d <= date_to:
        out.append(d.strftime("%Y-%m"))
        d = (d + timedelta(days=32)).replace(day=1)
    return out


def process_month(month, path, workers, date_from=None, date_to=None):
    """把已下載的匯出檔寫進試算表。成功回傳 dict，失敗回傳 None。"""
    if not path:
        print(f"{month} 匯出失敗（細節見上方報告）")
        _notify_failure(f"{month} 匯出失敗（可能密碼改了、網站改版或電腦沒網路）")
        return None
    df = pd.read_excel(path, dtype=str).fillna("")
    if not work_hours.is_uniwork_attendance(df):
        print(f"{month} 匯出檔格式不符（欄位和預期不同），已停止，不寫入")
        _notify_failure(f"{month} 匯出檔格式和預期不同，已停止寫入")
        return None
    records, _preview, problems = work_hours.parse_uniwork_attendance(df, workers, site_ot=dict(uniwork_export.SITE_OT))
    if date_from and date_to:  # 只處理選定區間內的日子，區間外已存的資料完全不動
        records = [r for r in records if date_from <= r[0] <= date_to]
    # 網站加班沒讀到的日子（讀取失敗／頁面沒資料）：已有 uniwork 寫入的舊值就保留，
    # 不要用「打卡推算」的值去蓋掉先前依網站算好的正確工時
    ok_days = uniwork_export.SITE_DAYS_OK
    existing = {(str(r["date"]), str(r["worker_id"])): r["hours"] for r in data_store._workhour_ws().get_all_records(expected_headers=data_store.WORKHOUR_HEADERS)
                if str(r.get("source", "")).startswith("uniwork") and str(r["date"]).startswith(month)}
    kept = 0
    for i, rec in enumerate(records):
        old = existing.get((rec[0], str(rec[1])))
        if rec[0] not in ok_days and old not in (None, ""):
            try:
                records[i] = (rec[0], rec[1], float(old)) + tuple(rec[3:])
                kept += 1
            except (TypeError, ValueError):
                pass
    if kept:
        print(f"{month}：{kept} 筆網站加班沒讀到，保留原有工時")
    # 以最新匯出檔為準：覆蓋舊值，並移除最新檔案已不存在的舊列
    n_new, n_upd, n_del = data_store.replace_uniwork_month(records, month, date_from=date_from, date_to=date_to)
    print(f"{month}：新增 {n_new}、覆蓋 {n_upd}、移除 {n_del} 筆；需留意 {len(problems)} 項（遲到/系統補登等，已照常計算）")
    return {"month": month, "new": n_new, "upd": n_upd, "del": n_del,
            "records": records, "problems": problems}


def sync_leaves(options):
    """把網站員工狀態頁讀到的「休假」同步到代辦系統的休假紀錄（再由休假紀錄帶到派工擋人、每日工時備註、工時單）。
    回傳 (新增天數, 移除天數)，沒讀到任何一天就回傳 None。失敗只印訊息，不影響工時同步。"""
    read_days = set(uniwork_export.LEAVE_DAYS_OK)
    if not read_days:
        print("休假：網站名單一天都沒讀到，休假紀錄不動")
        return None
    site_leave = dict(uniwork_export.SITE_LEAVE)
    leaves = {}
    for opt in options:
        sid = data_store.worker_id_of(opt)
        leaves[opt] = {d for d, ids in site_leave.items() if sid in ids}
    try:
        n_add, n_del = data_store.sync_site_leaves(leaves, read_days)
    except Exception as e:
        print(f"休假同步發生錯誤：{type(e).__name__}" + ("" if os.environ.get("GITHUB_ACTIONS") else f": {e}"))
        return None
    print(f"休假：讀了 {len(read_days)} 天，新增 {n_add} 天、移除 {n_del} 天")
    return n_add, n_del


def build_success_message(results, today):
    """同步成功的 Discord 訊息：只顯示同步日期與資料更新到哪一天，不含姓名與工時。"""
    dates = [d for res in results for (d, *_rest) in res["records"]]
    latest = max(dates) if dates else "（尚無打卡資料）"
    return f"✅ {today.isoformat()} uniwork 工時已同步成功（資料更新至 {latest}）"


STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sync_state.txt")


def _read_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _write_state(day):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write(day.isoformat())
    except OSError:
        pass


def _mark(**kv):
    """把同步狀態寫回試算表，讓網頁看得到「進行中／成功／失敗」。寫失敗不影響同步本身。"""
    try:
        data_store.set_sync_state(**kv)
    except Exception as e:
        print(f"（同步狀態寫回失敗：{type(e).__name__}）")


def poll():
    """每分鐘由 Windows 排程呼叫一次：只讀一格狀態，網頁上有人按「立即同步」才真的去抓。沒事時什麼都不印。"""
    _load_local_settings()
    try:
        state = data_store.get_sync_state()
    except Exception as e:
        print(f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S} 讀取同步要求失敗：{type(e).__name__}")
        return 1
    if state.get("status") != "pending":
        return 0
    print(f"{datetime.now(TZ):%Y-%m-%d %H:%M:%S} 收到網頁上的立即同步要求（{state.get('requested_by', '')}）")
    rng = None
    try:
        f_, t_ = date.fromisoformat(state.get("range_from", "")), date.fromisoformat(state.get("range_to", ""))
        if f_ <= t_:
            rng = (f_, t_)
    except ValueError:
        pass  # 沒選區間（或格式不對）：照原本的整月同步
    try:
        return main(manual=True, date_range=rng)
    except Exception as e:  # main 之外的意外：至少把「失敗」寫回去，網頁才不會一直轉圈
        _mark(status="error", message=f"同步失敗（{type(e).__name__}）", finished_at=datetime.now(timezone.utc).isoformat())
        raise


def main(if_needed=False, manual=False, date_range=None):
    """if_needed=True（登入補跑用）：今天已經同步成功過、或還沒到 09:00（每日排程會處理）就直接略過，
    只有「9 點時電腦沒開、之後才開機登入」這種情況才真的執行。"""
    now = datetime.now(TZ)
    today = now.date()
    if if_needed:
        if _read_state() == today.isoformat():
            print(f"{today} 已同步成功過，略過")
            return 0
        if now.hour < 9:
            print("還沒到 09:00，等每日排程執行，略過")
            return 0
    _load_local_settings()
    _mark(status="running", started_at=datetime.now(timezone.utc).isoformat())
    uniwork_export.OUT_DIR = SYNC_TMP_DIR
    worker_options = list(data_store.get_options("worker"))
    workers = [(data_store.worker_id_of(w), data_store.worker_name_of(w)) for w in worker_options]
    leave_result = None
    ok = True
    results = []
    try:
        if date_range:
            months = months_in_range(*date_range)
            iso_from, iso_to = date_range[0].isoformat(), date_range[1].isoformat()
            print(f"只同步 {iso_from} ～ {iso_to}（月份 {', '.join(months)}）")
        else:
            months = months_to_sync(today, manual=manual)
            iso_from = iso_to = None
        try:
            paths = uniwork_export.run_months(None, months, headed=False, day_range=date_range)  # 登入一次、依序匯出
        except Exception as e:
            paths = {m: None for m in months}
            print(f"匯出階段發生錯誤：{type(e).__name__}" + ("" if os.environ.get("GITHUB_ACTIONS") else f": {e}"))
        if any(paths.values()) and not uniwork_export.SITE_DAYS_OK and today.day > 1:
            print("網站加班一天都沒讀到：沿用已存的工時，沒有已存值的日子暫用打卡推算")
            _notify_failure("網站加班讀取不到（可能網站改版），這次已沿用原有工時，請檢查")
        leave_result = sync_leaves(worker_options)
        for month in months:
            try:
                res = process_month(month, paths.get(month), workers, iso_from, iso_to)
                if res:
                    results.append(res)
                else:
                    ok = False
            except Exception as e:  # 一個月失敗不影響另一個月
                if os.environ.get("GITHUB_ACTIONS"):
                    print(f"{month} 發生錯誤：{type(e).__name__}")  # 公開日誌只印類型
                else:
                    print(f"{month} 發生錯誤：{type(e).__name__}: {e}")  # 在自己電腦上印完整原因
                    traceback.print_exc()
                _notify_failure(f"{month} 發生錯誤：{type(e).__name__}")
                ok = False
    finally:
        shutil.rmtree(SYNC_TMP_DIR, ignore_errors=True)  # 刪除下載檔與失敗截圖
    finished = datetime.now(timezone.utc).isoformat()
    if ok and results:
        _write_state(today)
        _discord(build_success_message(results, today))
        dates = [d for res in results for (d, *_rest) in res["records"]]
        span = f"已同步 {iso_from[5:]}～{iso_to[5:]}，" if date_range else ""
        if leave_result and any(leave_result):
            span += f"休假 +{leave_result[0]}／-{leave_result[1]} 天，"
        _mark(status="ok", message=f"{span}資料更新至 {max(dates) if dates else '（尚無打卡資料）'}", finished_at=finished, last_ok_at=finished)
    else:
        _mark(status="error", message="同步失敗，請看電腦上的 sync_log.txt 或 Discord 通知", finished_at=finished)
    return 0 if ok else 1


if __name__ == "__main__":
    if "--poll" in sys.argv:
        sys.exit(poll())
    sys.exit(main(if_needed="--if-needed" in sys.argv))
