"""每天自動：從 uniwork 匯出「昨天所在月份」的出勤資料 → 算工時 → 寫進 Google 試算表 WorkHours。
給 GitHub Actions 用（uniwork_sync.yml）。帳密／試算表金鑰都從環境變數（GitHub Secrets）來。
安全：下載檔只放在執行主機的暫存資料夾、用完即刪；輸出只印「筆數」，不印任何姓名或工時，
因為這個 repo 是公開的，Actions 日誌誰都看得到。"""
import os
import shutil
import sys
import traceback
from datetime import datetime, timedelta, timezone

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


def months_to_sync(today):
    """每個月前 5 天（現場常在月初補上個月底的打卡／加班）要同時抓上個月與當月；其餘只抓當月。"""
    cur = today.strftime("%Y-%m")
    if today.day <= 5:
        prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        return [prev, cur]
    return [cur]


def process_month(month, path, workers):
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
    records, _preview, problems = work_hours.parse_uniwork_attendance(df, workers)
    # 以最新匯出檔為準：覆蓋舊值，並移除最新檔案已不存在的舊列
    n_new, n_upd, n_del = data_store.replace_uniwork_month(records, month)
    print(f"{month}：新增 {n_new}、覆蓋 {n_upd}、移除 {n_del} 筆；需留意 {len(problems)} 項（遲到/系統補登等，已照常計算）")
    return {"month": month, "new": n_new, "upd": n_upd, "del": n_del,
            "records": records, "problems": problems}


def build_success_message(results, workers, yesterday):
    """同步成功的 Discord 訊息：各月寫入筆數＋昨天的出勤摘要。"""
    names = {w: n for w, n in workers}
    lines = ["✅ **uniwork 工時同步完成**"]
    for r in results:
        lines.append(f"・{r['month']}：新增 {r['new']}、更新 {r['upd']}、移除 {r['del']} 筆")
    y = yesterday.isoformat()
    ys = [(wid, h, t_in, t_out) for res in results for (d, wid, h, t_in, t_out) in res["records"] if d == y]
    ys = list({x[0]: x for x in ys}.values())
    if ys:
        total = sum(x[1] for x in ys)
        ot = sum(max(0, x[1] - 8) for x in ys)
        lines.append(f"📅 昨天（{y}）出勤 {len(ys)} 人，總工時 {total:g} 小時，加班合計 {ot:g} 小時")
        top = sorted((x for x in ys if x[1] > 8), key=lambda x: -x[1])
        if top:
            lines.append("加班：" + "、".join(f"{names.get(x[0], x[0])}＋{x[1] - 8:g}H" for x in top))
    else:
        lines.append(f"📅 昨天（{y}）沒有出勤紀錄（可能是假日，或下班打卡還沒同步）")
    notes = [p for res in results for p in res["problems"] if p.startswith(y)]
    if notes:
        lines.append("⚠️ 昨天需留意：" + "；".join(n[len(y):].strip() for n in notes[:8]))
    return "\n".join(lines)


def main():
    _load_local_settings()
    uniwork_export.OUT_DIR = SYNC_TMP_DIR
    today = datetime.now(TZ).date()
    workers = [(data_store.worker_id_of(w), data_store.worker_name_of(w)) for w in data_store.get_options("worker")]
    ok = True
    results = []
    try:
        months = months_to_sync(today)
        try:
            paths = uniwork_export.run_months(None, months, headed=False)  # 登入一次、依序匯出
        except Exception as e:
            paths = {m: None for m in months}
            print(f"匯出階段發生錯誤：{type(e).__name__}" + ("" if os.environ.get("GITHUB_ACTIONS") else f": {e}"))
        for month in months:
            try:
                res = process_month(month, paths.get(month), workers)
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
    if ok and results:
        _discord(build_success_message(results, workers, today - timedelta(days=1)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
