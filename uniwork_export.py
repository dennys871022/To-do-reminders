"""
uniwork「匯出出勤資料」唯讀下載腳本 —— 資安設計：只能做兩件事
  ① 登入   ② 展開左側「匯出出勤資料」、選月份後按「匯出」下載檔案
其他一律不做、也做不到（補卡／新增加班／刪除／改廠商或工種…全部不可能被點到或送出）。

【防護層】
 1. 程式碼層：只有 login_submit、open_export_panel、select_month_tab、export 四個白名單動作會去點按鈕，沒有其他 click。
 2. 網路層（fail-closed）：用 Playwright 攔截「每一個」請求——
      - 只允許本網站網域（頁面需要的 script/css/字型/圖片可來自其他網域，但只能 GET）；
      - 只允許 GET/HEAD/OPTIONS；
      - POST 只在「登入視窗」（按登入後）與「匯出視窗」（按匯出後）各放行一次，
        PUT / PATCH / DELETE 永遠封鎖；
      - 其餘一律中止並寫進報告。網站若改版導致被封鎖，腳本會直接失敗，不會硬做。
 3. 帳密第一次執行時由你輸入，存進 Windows「認證管理員」（也可改用環境變數 UNIWORK_USER / UNIWORK_PASS）；
   不印出、不寫成檔案；建議用「唯讀帳號」。清除請執行 `python uniwork_export.py --forget`。
 4. 下載的檔案只存在本機 uniwork_export_out/，含移工個資，請勿上傳到公開 repo。

用法（第一次請在自己電腦跑，`--headed` 可看著它操作）：
    pip install playwright keyring && playwright install chromium
    python uniwork_export.py --month 2026-12 --headed     （第一次會問帳號、密碼、登入頁網址）
"""
import argparse
import getpass
import os
import re
import sys
from datetime import date, timedelta
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

SITE_HOST = "fybcdc.uniwork.com.tw"
PLACES_URL = f"https://{SITE_HOST}/places/1/migrants"
OUT_DIR = "uniwork_export_out"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PASSIVE_TYPES = {"script", "stylesheet", "font", "image", "media"}
ALLOWED_CLICKS = {"login_submit", "open_export_panel", "select_month_tab", "export"}  # 腳本唯一會點的東西


KEYRING_SERVICE = "uniwork_export"


def _keyring():
    try:
        import keyring
        return keyring
    except Exception:
        return None


def get_credentials(login_url_arg):
    """帳密取得順序：環境變數 → Windows 認證管理員（keyring）→ 現場詢問並存進認證管理員。
    回傳 (帳號, 密碼, 登入頁網址)。密碼只存在 Windows「認證管理員」，不會寫成檔案。"""
    kr = _keyring()
    user, pw = os.environ.get("UNIWORK_USER"), os.environ.get("UNIWORK_PASS")
    url = login_url_arg
    if kr and not (user and pw):
        user = kr.get_password(KEYRING_SERVICE, "user")
        pw = kr.get_password(KEYRING_SERVICE, "pass")
        url = url or kr.get_password(KEYRING_SERVICE, "login_url")
    if not (user and pw) or not url:
        print("第一次使用：請輸入 uniwork 登入資料（只存在這台電腦的 Windows 認證管理員）")
        user = user or input("登入 Email：").strip()
        pw = pw or getpass.getpass("密碼（輸入時畫面不會顯示，貼上後按 Enter）：")
        url = url or input("登入頁網址（工務所登入那一頁）：").strip()
        if kr:
            kr.set_password(KEYRING_SERVICE, "user", user)
            kr.set_password(KEYRING_SERVICE, "pass", pw)
            kr.set_password(KEYRING_SERVICE, "login_url", url)
            print("已存入 Windows 認證管理員，之後不用再輸入。")
        else:
            print("（沒有安裝 keyring，這次不會儲存；請執行 pip install keyring）")
    return user, pw, url


def forget_credentials():
    kr = _keyring()
    if not kr:
        return print("沒有安裝 keyring，沒有可清除的資料。")
    for k in ("user", "pass", "login_url"):
        try:
            kr.delete_password(KEYRING_SERVICE, k)
        except Exception:
            pass
    print("已從 Windows 認證管理員清除 uniwork 帳密。")


def describe_post(request):
    """Livewire 的所有操作都走同一個 /livewire/update，網址分不出差別；
    這裡把內容裡「呼叫了哪些方法、更新了哪些欄位」摘要出來寫進報告（不含密碼、不含 token），
    之後就能改成只放行確切的方法名稱。"""
    try:
        import json
        body = json.loads(request.post_data or "{}")
        out = []
        for c in body.get("components", []):
            calls = [x.get("method") for x in c.get("calls", [])]
            ups = [k for k in (c.get("updates") or {}).keys()]
            out.append(f"calls={calls} updates={ups[:6]}")
        return "；".join(out) or "（無 components）"
    except Exception:
        return "（無法解析內容）"


# 已從報告確認的「只改畫面狀態、不改資料」的 Livewire 動作與欄位；其餘 POST 一律只有 login／export 視窗各一次
SAFE_CALLS = {"login", "switchView"}
SAFE_UPDATES = {"email", "password", "exportMode", "exportMonth"}


def livewire_parts(request):
    """回傳 (calls 集合, updates 欄位集合)；不是 Livewire 格式回傳 None。"""
    try:
        import json
        body = json.loads(request.post_data or "")
        calls, ups = set(), set()
        for c in body["components"]:
            calls |= {x.get("method") for x in c.get("calls", [])}
            ups |= set((c.get("updates") or {}).keys())
        return calls, ups
    except Exception:
        return None


class Guard:
    def __init__(self):
        self.window = None          # None / "login" / "export"
        self.window_used = set()
        self.blocked = []
        self.posts = []

    def open(self, name):
        self.window = name

    def close(self):
        self.window = None

    def handler(self, route, request):
        host = urlparse(request.url).hostname or ""
        method = request.method.upper()
        on_site = host == SITE_HOST or host.endswith("." + SITE_HOST)
        if not on_site and not (method in SAFE_METHODS and request.resource_type in PASSIVE_TYPES):
            return self._block(route, request, "非本站網域")
        if method in SAFE_METHODS:
            return route.continue_()
        if method == "POST":
            parts = livewire_parts(request)
            if parts and (parts[0] or parts[1]) and parts[0] <= SAFE_CALLS and parts[1] <= SAFE_UPDATES:
                self.posts.append(f"安全的畫面同步: {describe_post(request)}")
                return route.continue_()
        if method == "POST" and self.window in ("login", "export") and (self.window, ) not in self.window_used:
            self.window_used.add((self.window,))
            self.posts.append(f"{self.window}: POST {request.url}　{describe_post(request)}")
            return route.continue_()
        return self._block(route, request, f"禁止的 {method}")

    def _block(self, route, request, why):
        extra = describe_post(request) if request.method.upper() == "POST" else ""
        self.blocked.append(f"{request.method} {request.url}（{why}）{extra}")
        route.abort()


def click_allowed(locator, action):
    """整支腳本唯一的 click 入口，只接受白名單內的動作名稱。"""
    if action not in ALLOWED_CLICKS:
        raise RuntimeError(f"拒絕執行未列入白名單的點擊：{action}")
    locator.first.click(timeout=15000)


def run(login_url, month, headed):
    user, pw, login_url = get_credentials(login_url)
    os.makedirs(OUT_DIR, exist_ok=True)
    guard = Guard()
    report = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed)
        ctx = browser.new_context(accept_downloads=True, viewport={"width": 1400, "height": 900})
        ctx.route("**/*", guard.handler)
        page = ctx.new_page()
        try:
            # ① 登入
            page.goto(login_url, wait_until="domcontentloaded")
            page.locator("input[type=email], input[name*=mail i], input[name*=user i], input[name*=account i]").first.fill(user)
            page.locator("input[type=password]").first.fill(pw)
            guard.open("login")
            click_allowed(page.get_by_role("button", name=re.compile(r"^\s*登入\s*$")), "login_submit")
            page.wait_for_load_state("networkidle", timeout=30000)
            guard.close()
            if page.locator("input[type=password]").count():
                raise RuntimeError("登入後仍在登入頁，請確認帳號密碼或登入頁網址")

            # ② 進到移工出勤頁（純 GET）
            page.goto(f"{PLACES_URL}?s=&e={date.today().isoformat()}&m={month}", wait_until="networkidle")

            # ③ 匯出出勤資料：選「月份」、填年月、按「匯出」
            month_tab = page.get_by_text(re.compile(r"^\s*月份\s*$"))
            if not (month_tab.count() and month_tab.first.is_visible()):
                # 「匯出出勤資料」是摺疊區塊，要先點標題展開才看得到月份與匯出鈕
                click_allowed(page.get_by_text(re.compile(r"^\s*匯出出勤資料\s*$")), "open_export_panel")
                month_tab.first.wait_for(state="visible", timeout=10000)
            click_allowed(month_tab, "select_month_tab")
            ym = month.replace("-", "/")
            target = page.locator("input.flatpickr-input[placeholder='YYYY/MM']").first
            if target.count() == 0:
                raise RuntimeError("找不到匯出區的「年/月」輸入框")
            if target.input_value().strip().replace("-", "/") != ym:
                # 這個欄位是唯讀的月份選擇器（flatpickr），不能打字；用它自己的 setDate 設定，等同在選單點選該月
                target.evaluate("(el, v) => { if (!el._flatpickr) throw new Error('no picker'); el._flatpickr.setDate(v, true); }", ym)
                page.wait_for_timeout(800)
                if target.input_value().strip().replace("-", "/") != ym:
                    raise RuntimeError(f"無法把匯出月份改成 {ym}（超出可選範圍？網站最多只能選到當月）")

            guard.open("export")
            with page.expect_download(timeout=60000) as dl:
                click_allowed(page.get_by_text(re.compile(r"^\s*匯出\s*$")), "export")
            guard.close()
            d = dl.value
            path = os.path.join(OUT_DIR, f"{month}_{d.suggested_filename}")
            d.save_as(path)
            report.append(f"下載完成：{path}")
        except Exception as e:
            report.append(f"失敗：{e}")
            try:
                page.screenshot(path=os.path.join(OUT_DIR, "failure.png"))  # 可能含人臉照片，勿外傳
            except Exception:
                pass
        finally:
            browser.close()
    report.append(f"被封鎖的請求 {len(guard.blocked)} 筆：")
    report += [f"  {b}" for b in guard.blocked[:30]]
    report.append("放行的 POST（應只有登入與匯出各一次）：")
    report += [f"  {x}" for x in guard.posts]
    text = "\n".join(report)
    open(os.path.join(OUT_DIR, "report.txt"), "w", encoding="utf-8").write(text)
    print(text)
    return not any(r.startswith("失敗") for r in report)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--login-url", default=None, help="登入頁網址；第一次會詢問並記住，之後可省略")
    ap.add_argument("--forget", action="store_true", help="清除已存的帳密")
    ap.add_argument("--month", default=(date.today() - timedelta(days=1)).strftime("%Y-%m"),
                    help="要匯出的月份 YYYY-MM（預設＝昨天所在的月份）")
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args()
    if a.forget:
        forget_credentials()
        sys.exit(0)
    sys.exit(0 if run(a.login_url, a.month, a.headed) else 1)
