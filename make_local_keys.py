"""把 Streamlit 的 Secrets（TOML）轉成 Windows 同步用的兩個檔案：google_key.json、sheet_id.txt。
全程只在你自己的電腦上做，金鑰不會傳給任何人。
用法：
  1. 用記事本新增 secrets.txt（放在這個資料夾），把 Streamlit「Manage app → Settings → Secrets」整段複製貼上，存檔。
  2. python make_local_keys.py
  3. 成功後會自動刪除 secrets.txt（裡面還有其他機密，不要留著）。"""
import json
import os
import sys
import tomllib

SRC = "secrets.txt"


def main():
    if not os.path.exists(SRC):
        sys.exit(f"找不到 {SRC}，請先照說明建立。")
    with open(SRC, "rb") as f:
        try:
            data = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            sys.exit(f"secrets.txt 格式讀不懂：{e}\n請確認是從 Streamlit Secrets 完整複製（含 [gcp_service_account] 那一段）。")
    key = data.get("gcp_service_account")
    sheet_id = data.get("GOOGLE_SHEET_ID")
    if not key or not sheet_id:
        sys.exit("secrets.txt 裡找不到 [gcp_service_account] 或 GOOGLE_SHEET_ID，請確認複製完整。")
    with open("google_key.json", "w", encoding="utf-8") as f:
        json.dump(dict(key), f, ensure_ascii=False)
    with open("sheet_id.txt", "w", encoding="utf-8") as f:
        f.write(str(sheet_id).strip())
    os.remove(SRC)
    print("完成：已產生 google_key.json 與 sheet_id.txt，並已刪除 secrets.txt。")


if __name__ == "__main__":
    main()
