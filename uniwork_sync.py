"""每天自動：從 uniwork 匯出「昨天所在月份」的出勤資料 → 算工時 → 寫進 Google 試算表 WorkHours。
給 GitHub Actions 用（uniwork_sync.yml）。帳密／試算表金鑰都從環境變數（GitHub Secrets）來。
安全：下載檔只放在執行主機的暫存資料夾、用完即刪；輸出只印「筆數」，不印任何姓名或工時，
因為這個 repo 是公開的，Actions 日誌誰都看得到。"""
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

import data_store
import uniwork_export
import work_hours

TZ = timezone(timedelta(hours=8))


def main():
    yesterday = (datetime.now(TZ) - timedelta(days=1)).date()
    month = yesterday.strftime("%Y-%m")
    path = uniwork_export.run(None, month, headed=False)
    try:
        if not path:
            print("匯出失敗（細節見上方報告）")
            return 1
        df = pd.read_excel(path, dtype=str).fillna("")
        if not work_hours.is_uniwork_attendance(df):
            print("匯出檔格式不符（欄位和預期不同），已停止，不寫入")
            return 1
        workers = [(data_store.worker_id_of(w), data_store.worker_name_of(w)) for w in data_store.get_options("worker")]
        records, _preview, problems = work_hours.parse_uniwork_attendance(df, workers)
        if not records:
            print(f"{month} 沒有可匯入的工時")
            return 0
        n_new, n_upd = data_store.upsert_workhours(records, source="uniwork自動")
        print(f"{month}：新增 {n_new} 筆、覆蓋 {n_upd} 筆；需留意 {len(problems)} 項（遲到/系統補登等，已照常計算）")
        return 0
    finally:
        shutil.rmtree(uniwork_export.OUT_DIR, ignore_errors=True)  # 刪除下載檔與失敗截圖


if __name__ == "__main__":
    sys.exit(main())
