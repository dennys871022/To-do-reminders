"""每天自動：從 uniwork 匯出「昨天所在月份」的出勤資料 → 算工時 → 寫進 Google 試算表 WorkHours。
給 GitHub Actions 用（uniwork_sync.yml）。帳密／試算表金鑰都從環境變數（GitHub Secrets）來。
安全：下載檔只放在執行主機的暫存資料夾、用完即刪；輸出只印「筆數」，不印任何姓名或工時，
因為這個 repo 是公開的，Actions 日誌誰都看得到。"""
import logging
import os
import shutil
import sys
import traceback
from datetime import datetime, timedelta, timezone

import pandas as pd

# 不是在 Streamlit 裡跑時，st.cache 會一直警告「missing ScriptRunContext」，無害但很吵，這裡關掉
for _name in ("streamlit", "streamlit.runtime.scriptrunner_utils.script_run_context",
              "streamlit.runtime.caching.cache_data_api", "streamlit.runtime.state.session_state_proxy"):
    logging.getLogger(_name).setLevel(logging.CRITICAL)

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


def _notify_failure(msg):
    url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not url:
        return
    try:
        import requests
        requests.post(url, json={"content": f"⚠️ uniwork 工時自動同步失敗：{msg}"}, timeout=15)
    except Exception:
        pass


def months_to_sync(today):
    """每個月前 5 天（現場常在月初補上個月底的打卡／加班）要同時抓上個月與當月；其餘只抓當月。"""
    cur = today.strftime("%Y-%m")
    if today.day <= 5:
        prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        return [prev, cur]
    return [cur]


def sync_one_month(month, workers):
    path = uniwork_export.run(None, month, headed=False)
    if not path:
        print(f"{month} 匯出失敗（細節見上方報告）")
        _notify_failure(f"{month} 匯出失敗（可能密碼改了、網站改版或電腦沒網路）")
        return False
    df = pd.read_excel(path, dtype=str).fillna("")
    if not work_hours.is_uniwork_attendance(df):
        print(f"{month} 匯出檔格式不符（欄位和預期不同），已停止，不寫入")
        _notify_failure(f"{month} 匯出檔格式和預期不同，已停止寫入")
        return False
    records, _preview, problems = work_hours.parse_uniwork_attendance(df, workers)
    # 以最新匯出檔為準：覆蓋舊值，並移除最新檔案已不存在的舊列
    n_new, n_upd, n_del = data_store.replace_uniwork_month(records, month)
    print(f"{month}：新增 {n_new}、覆蓋 {n_upd}、移除 {n_del} 筆；需留意 {len(problems)} 項（遲到/系統補登等，已照常計算）")
    return True


def main():
    _load_local_settings()
    uniwork_export.OUT_DIR = SYNC_TMP_DIR
    today = datetime.now(TZ).date()
    workers = [(data_store.worker_id_of(w), data_store.worker_name_of(w)) for w in data_store.get_options("worker")]
    ok = True
    try:
        for month in months_to_sync(today):
            try:
                ok = sync_one_month(month, workers) and ok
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
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
