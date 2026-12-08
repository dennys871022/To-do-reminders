"""唯讀探測：只登入、只「看」員工狀態頁上指定日期每個人的「上班~下班 +nH」加班顯示，存成文字檔。
不點任何按鈕（補卡／新增加班／刪除都不會碰）；網路層只放行登入，其他 POST 一律封鎖。
用法：python uniwork_probe_ot.py --date 2026-12-07
結果：uniwork_export_out\\ot_probe.txt（只有文字，沒有照片；內含姓名與工時，請自行決定要不要貼給我）"""
import argparse
import os
import re

from playwright.sync_api import sync_playwright

import uniwork_export as ux

TIME_RE = re.compile(r"\d{1,2}:\d{2}\s*~\s*\d{1,2}:\d{2}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="YYYY-MM-DD")
    ap.add_argument("--login-url", default=None)
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args()
    user, pw, login_url = ux.get_credentials(a.login_url)
    os.makedirs(ux.OUT_DIR, exist_ok=True)
    guard = ux.Guard()
    lines = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not a.headed)
        ctx = browser.new_context(viewport={"width": 1400, "height": 900})
        ctx.route("**/*", guard.handler)
        page = ctx.new_page()
        try:
            ux._login(page, login_url, user, pw)
            page.goto(f"{ux.PLACES_URL}?s=&e={a.date}&m={a.date[:7]}", wait_until="networkidle")
            page.wait_for_timeout(1500)
            lines.append(f"頁面網址：{page.url}")
            for el in page.locator("input.flatpickr-input").all():
                try:
                    lines.append(f"日期欄位 placeholder={el.get_attribute('placeholder')} 值={el.input_value()}")
                except Exception:
                    pass
            rows = page.locator("tr")
            n = rows.count()
            lines.append(f"tr 數量：{n}")
            hit = 0
            for i in range(n):
                t = rows.nth(i).inner_text()
                if TIME_RE.search(t):
                    hit += 1
                    lines.append(f"--- row {i} ---")
                    lines.append(" | ".join(x.strip() for x in t.splitlines() if x.strip()))
            lines.append(f"含「上班~下班」的列：{hit}")
            if hit == 0:  # 不是 table 時，退而求其次存整頁文字
                lines.append("=== 整頁文字 ===")
                lines.append(page.inner_text("body"))
        except Exception as e:
            lines.append(f"失敗：{e}")
        finally:
            browser.close()
    lines.append(f"被封鎖的請求 {len(guard.blocked)} 筆：")
    lines += [f"  {b}" for b in guard.blocked[:20]]
    out = os.path.join(ux.OUT_DIR, "ot_probe.txt")
    open(out, "w", encoding="utf-8").write("\n".join(lines))
    print(f"完成：{out}（{len(lines)} 行）")


if __name__ == "__main__":
    main()
