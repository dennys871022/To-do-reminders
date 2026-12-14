"""
uniwork「匯出出勤資料」唯讀下載腳本 —— 資安設計：只能做兩件事
  ① 登入   ② 展開左側「匯出出勤資料」、選月份後按「匯出」下載檔案
  另外「唯讀」用網址切日期，讀員工狀態頁上每人顯示的「+nH」加班（只有 GET，不點任何按鈕）
其他一律不做、也做不到（補卡／新增加班／刪除／改廠商或工種…全部不可能被點到或送出）。

【防護層】
 1. 程式碼層：只有 login_submit、open_export_panel、select_month_tab、export 四個白名單動作會去點按鈕，沒有其他 click。
 2. 網路層（fail-closed）：用 Playwright 攔截「每一個」請求——
      - 只允許本網站網域（頁面需要的 script/css/字型/圖片可來自其他網域，但只能 GET）；
      - 只允許 GET/HEAD/OPTIONS；
      - POST 只放行 Livewire 的 login／switchView／月份欄位同步，以及按下匯出後視窗內的 export；
        PUT / PATCH / DELETE 與任何其他動作（刪除、補卡、新增加班…）永遠封鎖；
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
    url = login_url_arg or os.environ.get("UNIWORK_LOGIN_URL")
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


# 已由報告確認：這些動作只改畫面狀態或登入；「export」只在按下匯出後的視窗內放行
SAFE_CALLS = {"login", "switchView"}
EXPORT_CALLS = {"export"}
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
        self.window = None          # None / "export"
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
            if parts and (parts[0] or parts[1]):
                calls, ups = parts
                allowed = SAFE_CALLS | (EXPORT_CALLS if self.window == "export" else set())
                if calls <= allowed and ups <= SAFE_UPDATES:
                    tag = "匯出" if calls & EXPORT_CALLS else "畫面同步"
                    self.posts.append(f"{tag}: {describe_post(request)}")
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


def _login(page, login_url, user, pw, tries=3):
    """登入；偶爾網站慢或限流會停在登入頁，所以最多試 3 次、每次之間等幾秒。"""
    last = None
    for i in range(tries):
        try:
            page.goto(login_url, wait_until="domcontentloaded")
            page.locator("input[type=email], input[name*=mail i], input[name*=user i], input[name*=account i]").first.fill(user)
            page.locator("input[type=password]").first.fill(pw)
            click_allowed(page.get_by_role("button", name=re.compile(r"^\s*登入\s*$")), "login_submit")
            # 登入成功＝密碼欄消失（頁面換掉）；等久一點，不要只靠 networkidle
            page.locator("input[type=password]").first.wait_for(state="detached", timeout=25000)
            page.wait_for_load_state("networkidle", timeout=30000)
            return
        except Exception as e:
            last = e
            page.wait_for_timeout(5000 * (i + 1))
    raise RuntimeError(f"登入失敗（試了 {tries} 次，請確認帳號密碼或登入頁網址）：{type(last).__name__}")


def _export_month(page, guard, month, report):
    page.goto(f"{PLACES_URL}?s=&e={date.today().isoformat()}&m={month}", wait_until="networkidle")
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
    try:
        with page.expect_download(timeout=60000) as dl:
            click_allowed(page.get_by_text(re.compile(r"^\s*匯出\s*$")), "export")
    finally:
        guard.close()
    d = dl.value
    path = os.path.join(OUT_DIR, f"{month}_{d.suggested_filename}")
    d.save_as(path)
    report.append(f"下載完成：{path}")
    return path


ROW_RE = re.compile(r"(\d{1,2}:\d{2})\s*~\s*(\d{1,2}:\d{2})(?:\s*\+\s*(\d+(?:\.\d+)?)\s*H)?")
ID_RE = re.compile(r"(?<!\d)(\d{4,12})\s+0\d{8,9}(?!\d)")
SITE_DAYS_OK = set()  # 網站加班「確實讀到資料」的日期；沒在裡面的日子不可拿打卡推算去蓋掉舊值
SITE_OT = {}  # {(日期 ISO, 網站員工編號): 網站顯示的加班時數}；run_months 每次會重填
SITE_LEAVE = {}  # {日期 ISO: {網站員工編號, ...}}：該天員工狀態頁顯示「休假」的人
LEAVE_DAYS_OK = set()  # 休假「確實讀到名單」的日期（頁面有出現員工列才算）；沒讀到的日子不可據此改動休假紀錄


def parse_status_rows(row_texts):
    """員工狀態頁每列文字 → {員工編號: 加班時數}。只收有「上班 ~ 下班」的列；
    沒有「+nH」代表網站上加班為 0。純文字解析，不做任何網站操作。"""
    out = {}
    for t in row_texts:
        m, i = ROW_RE.search(t), ID_RE.search(t)
        if m and i:
            out[i.group(1)] = float(m.group(3)) if m.group(3) else 0.0
    return out


def parse_leave_rows(row_texts):
    """員工狀態頁每列文字 → (讀到的員工編號集合, 休假的員工編號集合)。
    休假＝狀態顯示「休假」且沒有上下班時間。純文字解析，不做任何網站操作。"""
    seen, leave = set(), set()
    for t in row_texts:
        i = ID_RE.search(t)
        if not i:
            continue
        seen.add(i.group(1))
        if "休假" in t and not ROW_RE.search(t):
            leave.add(i.group(1))
    return seen, leave


def _read_overtime_days(page, month, report, day_range=None):
    """唯讀：逐日用網址（?e=日期）切到員工狀態頁，讀每個人當天網站顯示的「+nH」。
    只有 GET 與讀文字，不點任何按鈕。昨天以前的日子才讀（今天還沒下班）。"""
    y, mo = int(month[:4]), int(month[5:7])
    d = date(y, mo, 1)
    today = date.today()
    # 加班只讀到昨天（今天還沒下班）；休假則讀到今天，這樣今天排休的人當天就能擋住派工
    last = min((date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)), today)
    if day_range:  # 只讀指定區間內的日子（網頁上選了日期區間時）
        d = max(d, day_range[0])
        last = min(last, day_range[1])
    n_days = n_fail = 0
    while d <= last:
        try:
            page.goto(f"{PLACES_URL}?s=&e={d.isoformat()}&m={month}", wait_until="networkidle")
            rows = page.locator("tr")
            texts = [rows.nth(i).inner_text() for i in range(rows.count())]
            seen, leave = parse_leave_rows(texts)
            if seen:
                LEAVE_DAYS_OK.add(d.isoformat())
                SITE_LEAVE[d.isoformat()] = leave
            if d < today:
                got = parse_status_rows(texts)
                for sid, ot in got.items():
                    SITE_OT[(d.isoformat(), sid)] = ot
                if got:
                    SITE_DAYS_OK.add(d.isoformat())
            n_days += 1
        except Exception as e:
            n_fail += 1
            report.append(f"讀取 {d} 加班失敗：{type(e).__name__}")
        d += timedelta(days=1)
    report.append(f"{month} 網站加班：讀了 {n_days} 天、失敗 {n_fail} 天")


def run_months(login_url, months, headed, read_overtime=True, day_range=None):
    """登入一次，依序匯出多個月份。回傳 {月份: 檔案路徑 或 None}。
    read_overtime=True 時另外唯讀抓網站顯示的加班時數放進 SITE_OT。"""
    SITE_OT.clear()
    SITE_DAYS_OK.clear()
    SITE_LEAVE.clear()
    LEAVE_DAYS_OK.clear()
    user, pw, login_url = get_credentials(login_url)
    os.makedirs(OUT_DIR, exist_ok=True)
    guard = Guard()
    report = []
    result = {m: None for m in months}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not headed)
        ctx = browser.new_context(accept_downloads=True, viewport={"width": 1400, "height": 900})
        ctx.route("**/*", guard.handler)
        page = ctx.new_page()
        try:
            _login(page, login_url, user, pw)
            for m in months:
                try:
                    result[m] = _export_month(page, guard, m, report)
                except Exception as e:  # 一個月失敗不影響下一個月
                    report.append(f"失敗（{m}）：{e}")
                    try:
                        page.screenshot(path=os.path.join(OUT_DIR, f"failure_{m}.png"))  # 可能含人臉照片，勿外傳
                    except Exception:
                        pass
            if read_overtime:
                for m in months:
                    try:
                        _read_overtime_days(page, m, report, day_range)
                    except Exception as e:
                        report.append(f"讀取加班失敗（{m}）：{type(e).__name__}")
        except Exception as e:
            report.append(f"失敗：{e}")
            try:
                page.screenshot(path=os.path.join(OUT_DIR, "failure.png"))
            except Exception:
                pass
        finally:
            browser.close()
    report.append(f"被封鎖的請求 {len(guard.blocked)} 筆：")
    report += [f"  {b}" for b in guard.blocked[:30]]
    report.append("放行的 POST（登入、畫面同步、匯出）：")
    report += [f"  {x}" for x in guard.posts]
    text = "\n".join(report)
    open(os.path.join(OUT_DIR, "report.txt"), "w", encoding="utf-8").write(text)
    print(text)
    return result


def run(login_url, month, headed):
    """單一月份：成功回傳下載檔路徑，失敗回傳 None。"""
    return run_months(login_url, [month], headed)[month]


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
