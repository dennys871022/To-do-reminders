"""畫面主題：每個主題就是一段 CSS（疊在 .streamlit/config.toml 的基底主題上）。
要新增主題：在 THEMES 加一組名稱 → CSS；切換選單會自動出現。"""

# 預設值（寶寶色）和 .streamlit/config.toml 的底色一致，所以寶寶色只需要微調細節
BABY = """
/* 寶寶色系：奶油白 FFF8F3／寶寶粉 F08FA8 F7C6D2／寶寶藍 BFE0F2／鵝黃 FFF0B5／薄荷 CDEFE0／薰衣草 E3D9F5 */
h1, h2, h3, h4 { color: #E0789A !important; }
div[data-testid="stVerticalBlockBorderWrapper"] { border-color: #F5CFD8 !important; background: #FFFDFB; border-radius: 18px; }
.stButton button, .stDownloadButton button, button[kind="secondaryFormSubmit"], button[kind="primaryFormSubmit"] {
    border-radius: 12px; border: 1px solid #A9D3EA; background: #DCEFF9; color: #52606B; }
.stButton button:hover, .stDownloadButton button:hover { border-color: #F08FA8; color: #7A3E52; background: #FFF0B5; }
button[kind="primary"], button[kind="primaryFormSubmit"] { background: #F08FA8 !important; color: #FFFFFF !important; border-color: #F08FA8 !important; }
div[data-testid="stAlert"] { border-radius: 14px; }
div[data-testid="stMetricValue"] { color: #E0789A; }
div[data-testid="stMetricLabel"], div[data-testid="stCaptionContainer"], div[data-testid="stCaptionContainer"] p { color: #8A8190 !important; opacity: 1 !important; }
div[data-testid="stExpander"] details { border-color: #F5CFD8 !important; border-radius: 14px; background: #FFFDFB; }
input, textarea, div[data-baseweb="select"] > div { border-radius: 12px !important; border-color: #BFE0F2 !important; }
div[data-testid="stRadio"] label:hover p { color: #E0789A; }
"""

# 石牆羊皮紙：羊皮紙底、調查兵團披風的墨綠、血紅、牆壁石灰、金色細線（只用配色與質感，不放任何角色或徽章圖）
AOT = """
/* 石牆羊皮紙：羊皮紙 E7DFCB／墨綠披風 3F5B3D 2C4030／血紅 8B1E1E／牆壁石灰 8E918B／舊金 B28B3C */
.stApp { background: #E7DFCB !important; color: #2F2B25 !important; }
header[data-testid="stHeader"] { background: transparent !important; }
.stApp::before { content: ""; position: fixed; top: 0; left: 0; right: 0; height: 7px; z-index: 999999;
    background: linear-gradient(90deg, #2C4030 0 72%, #B28B3C 72% 74%, #8B1E1E 74% 90%, #B28B3C 90% 92%, #2C4030 92%); }
.stApp p, .stApp li, .stApp label, .stApp [data-testid="stMarkdownContainer"],
.stApp [data-testid="stWidgetLabel"] p, .stApp [data-testid="stCheckbox"] label p { color: #2F2B25 !important; }
h1, h2, h3, h4 { color: #2C4030 !important; letter-spacing: 0.06em;
    font-family: "Noto Serif TC", "Source Han Serif TC", "PMingLiU", "MingLiU", "Songti TC", serif !important; }
h1 { border-bottom: 2px solid #B28B3C; padding-bottom: 0.2rem; }
div[data-testid="stVerticalBlockBorderWrapper"] { border: 1px solid #A59D86 !important; border-left: 4px solid #3F5B3D !important;
    background: #F2ECDA; border-radius: 4px; }
.stButton button, .stDownloadButton button, button[kind="secondaryFormSubmit"], button[kind="primaryFormSubmit"] {
    border-radius: 4px; border: 1px solid #6F7468; background: #D8CFB5; color: #2F2B25 !important; }
.stButton button p, .stDownloadButton button p { color: inherit !important; }
.stButton button:hover, .stDownloadButton button:hover { border-color: #2C4030; background: #3F5B3D; color: #F2ECDA !important; }
button[kind="primary"], button[kind="primaryFormSubmit"] { background: #8B1E1E !important; color: #F6EFE0 !important; border-color: #6B1515 !important; }
button[kind="primary"] p, button[kind="primaryFormSubmit"] p { color: #F6EFE0 !important; }
div[data-testid="stAlert"] { border-radius: 4px; background: #EFE8D4 !important; border-left: 4px solid #B28B3C; }
div[data-testid="stAlert"] p { color: #2F2B25 !important; }
div[data-testid="stMetricValue"], div[data-testid="stMetricValue"] * { color: #8B1E1E !important; font-family: "Noto Serif TC", "PMingLiU", "Songti TC", serif; }
div[data-testid="stMetricLabel"], div[data-testid="stCaptionContainer"], div[data-testid="stCaptionContainer"] p { color: #5E5A4F !important; opacity: 1 !important; }
div[data-testid="stExpander"] details { border: 1px solid #A59D86 !important; border-left: 4px solid #8E918B !important; border-radius: 4px; background: #F2ECDA; }
[data-testid="stDateInputField"], [data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"],
[data-testid="stTextAreaRootElement"], [data-testid="stSelectbox"] div[role="group"], [data-testid="stMultiSelect"] div[role="group"],
div[data-baseweb="select"] > div, div[data-baseweb="input"], div[data-baseweb="base-input"], div[data-baseweb="textarea"] {
    background: #DDD4BC !important; border: 1px solid #8E918B !important; border-radius: 4px !important; }
.stApp input[type="text"], .stApp input[type="number"], .stApp input[type="search"], .stApp textarea { background: transparent !important; color: #2F2B25 !important; }
/* 單選圓點、開關、勾選框：被選中時用墨綠／血紅，不是主題預設的粉紅 */
label[data-testid="stRadioOption"][data-selected="true"] > div > div:first-child { background: #8B1E1E !important; border-color: #8B1E1E !important; }
label[data-baseweb="radio"] > div:first-child { border-color: #8B1E1E !important; }
label:has(input[role="switch"]:checked) > div:first-child { background: #3F5B3D !important; }
label:has(input[type="checkbox"]:not([role="switch"]):checked) > div:first-child { background: #3F5B3D !important; border-color: #3F5B3D !important; }
[data-testid="stPopoverButton"] { background: #D8CFB5 !important; border: 1px solid #6F7468 !important; border-radius: 4px !important; color: #2F2B25 !important; }
div[data-testid="stRadio"] label:hover p { color: #8B1E1E !important; }
div[data-testid="stRadio"] label p, .stButton button p { filter: sepia(0.45) saturate(0.7); }
"""

def _light(bg, card, accent, soft, text, sub, extra=""):
    """淺色主題範本：bg 頁面底色、card 卡片底色、accent 主色(標題／主按鈕／選取)、soft 按鈕淡底色、text 文字、sub 說明小字。"""
    return f"""
.stApp {{ background: {bg} !important; color: {text} !important; }}
header[data-testid="stHeader"] {{ background: transparent !important; }}
.stApp p, .stApp li, .stApp label, .stApp [data-testid="stMarkdownContainer"],
.stApp [data-testid="stWidgetLabel"] p, .stApp [data-testid="stCheckbox"] label p {{ color: {text} !important; }}
h1, h2, h3, h4 {{ color: {accent} !important; }}
div[data-testid="stVerticalBlockBorderWrapper"] {{ border: 1px solid {soft} !important; background: {card}; border-radius: 14px; }}
.stButton button, .stDownloadButton button, button[kind="secondaryFormSubmit"], button[kind="primaryFormSubmit"] {{
    border-radius: 10px; border: 1px solid {soft}; background: {soft}; color: {text} !important; }}
.stButton button p, .stDownloadButton button p {{ color: inherit !important; }}
.stButton button:hover, .stDownloadButton button:hover {{ border-color: {accent}; background: {accent}; color: #FFFFFF !important; }}
button[kind="primary"], button[kind="primaryFormSubmit"] {{ background: {accent} !important; color: #FFFFFF !important; border-color: {accent} !important; }}
button[kind="primary"] p, button[kind="primaryFormSubmit"] p {{ color: #FFFFFF !important; }}
div[data-testid="stAlert"] {{ border-radius: 12px; }}
div[data-testid="stMetricValue"], div[data-testid="stMetricValue"] * {{ color: {accent} !important; }}
div[data-testid="stMetricLabel"], div[data-testid="stCaptionContainer"], div[data-testid="stCaptionContainer"] p {{ color: {sub} !important; opacity: 1 !important; }}
div[data-testid="stExpander"] details {{ border: 1px solid {soft} !important; border-radius: 12px; background: {card}; }}
[data-testid="stDateInputField"], [data-testid="stTextInputRootElement"], [data-testid="stNumberInputContainer"],
[data-testid="stTextAreaRootElement"], [data-testid="stSelectbox"] div[role="group"], [data-testid="stMultiSelect"] div[role="group"],
div[data-baseweb="select"] > div, div[data-baseweb="input"], div[data-baseweb="base-input"], div[data-baseweb="textarea"] {{
    background: {card} !important; border: 1px solid {soft} !important; border-radius: 10px !important; }}
.stApp input[type="text"], .stApp input[type="number"], .stApp input[type="search"], .stApp textarea {{ background: transparent !important; color: {text} !important; }}
label[data-testid="stRadioOption"][data-selected="true"] > div > div:first-child {{ background: {accent} !important; border-color: {accent} !important; }}
label[data-baseweb="radio"] > div:first-child {{ border-color: {accent} !important; }}
label:has(input[role="switch"]:checked) > div:first-child {{ background: {accent} !important; }}
label:has(input[type="checkbox"]:not([role="switch"]):checked) > div:first-child {{ background: {accent} !important; border-color: {accent} !important; }}
[data-testid="stPopoverButton"] {{ background: {soft} !important; border: 1px solid {soft} !important; border-radius: 10px !important; color: {text} !important; }}
div[data-testid="stRadio"] label:hover p {{ color: {accent} !important; }}
{extra}
"""


MINT = _light("#EAF5EE", "#F8FCF9", "#2E7D5B", "#CDE6D6", "#22332A", "#5B6F63")
OCEAN = _light("#E8F2FA", "#F7FBFE", "#1E6FA8", "#C9E0F2", "#1F2F3D", "#587084")
SUNSET = _light("#FFF1E3", "#FFFAF4", "#D9661F", "#F9D6B3", "#3A2A1E", "#7D6552")
LAVENDER = _light("#F1ECFA", "#FBF9FE", "#7A5CC2", "#DAD0F1", "#2E2740", "#6E6585")
LATTE = _light("#F2E9DF", "#FBF7F2", "#7B4B2A", "#E2D1BE", "#33261C", "#7A6756")
MINIMAL = _light("#F3F4F6", "#FFFFFF", "#374151", "#E2E5EA", "#1F2937", "#6B7280")

# ---- 圖案主題：全部是自己畫的幾何圖案(網點、速度線、星星、波浪)，不使用任何角色、標誌或作品圖 ----
_BAR = '.stApp::before {{ content: ""; position: fixed; top: 0; left: 0; right: 0; height: 8px; z-index: 999999; background: {bg}; }}'

# 黑紅漫畫風：紙張底＋紅色網點，頂端黑紅警示斜紋
MANGA = _light("#F2EEE7", "#FBF9F5", "#C1121F", "#E6D9D0", "#1A1A1A", "#5C5650", extra=(
    ".stApp { background-image: radial-gradient(circle, rgba(193,18,31,0.16) 1.6px, transparent 2.2px) !important; background-size: 14px 14px !important; }\n"
    + _BAR.format(bg="repeating-linear-gradient(45deg, #111 0 10px, #C1121F 10px 20px)")))

# 熱血速度線：從畫面中心放射的橘色線條，頂端橘藍條
SPEED = _light("#FFF4E0", "#FFFBF2", "#E8590C", "#FBD7A8", "#2B1D10", "#7A6247", extra=(
    ".stApp { background-image: repeating-conic-gradient(from 0deg at 50% 30%, rgba(255,140,0,0.13) 0deg 3deg, transparent 3deg 9deg) !important; background-attachment: fixed !important; }\n"
    + _BAR.format(bg="linear-gradient(90deg, #E8590C 0 60%, #1C7ED6 60%)")))

# 魔法少女星光：粉彩漸層＋閃爍小星點
SPARKLE = _light("#FDEBF5", "#FFF8FC", "#D6409F", "#F6CDE6", "#3B2038", "#80607D", extra=(
    ".stApp { background-image: radial-gradient(circle at 20% 30%, rgba(255,255,255,0.95) 2px, transparent 3px),"
    " radial-gradient(circle at 70% 60%, rgba(255,255,255,0.9) 2.5px, transparent 3.5px),"
    " radial-gradient(circle at 45% 85%, rgba(214,64,159,0.25) 1.5px, transparent 2.5px),"
    " linear-gradient(160deg, #FDEBF5 0%, #E9E4FB 100%) !important; background-size: 130px 130px, 170px 170px, 90px 90px, 100% 100% !important; background-attachment: fixed !important; }\n"
    + _BAR.format(bg="linear-gradient(90deg, #F8A5D2, #B8A4F5, #9AD8F5)")))

# 和風青海波：藍色層疊波浪紋（日本傳統幾何圖案）
WAVE = _light("#E7F0F4", "#F6FAFB", "#1D5C80", "#C6DCE6", "#1B2D38", "#587383", extra=(
    ".stApp { background-image: repeating-radial-gradient(circle at 50% 100%, transparent 0 9px, rgba(29,92,128,0.13) 9px 11px) !important; background-size: 56px 28px !important; }\n"
    + _BAR.format(bg="linear-gradient(90deg, #1D5C80 0 80%, #C1121F 80%)")))

# 賽博夜景(淺色版)：青藍格線＋洋紅點綴
GRID = _light("#EAF2F8", "#F8FBFE", "#0B7285", "#C7E3EA", "#12262E", "#547179", extra=(
    ".stApp { background-image: linear-gradient(rgba(11,114,133,0.10) 1px, transparent 1px), linear-gradient(90deg, rgba(11,114,133,0.10) 1px, transparent 1px) !important; background-size: 32px 32px !important; }\n"
    + _BAR.format(bg="linear-gradient(90deg, #0B7285 0 70%, #D6336C 70%)")))

# 電鋸工業風：粗黑紅配色＋頂端鋸齒邊＋交叉斜線紙紋（全部是自己畫的幾何圖案）
SAW = _light("#EFE9E1", "#FAF7F2", "#B3001B", "#E4D6CB", "#111111", "#57504A", extra=(
    ".stApp { background-image: repeating-linear-gradient(45deg, rgba(0,0,0,0.045) 0 1px, transparent 1px 7px),"
    " repeating-linear-gradient(-45deg, rgba(179,0,27,0.05) 0 1px, transparent 1px 9px) !important; }\n"
    ".stApp::before { content: \"\"; position: fixed; top: 0; left: 0; right: 0; height: 16px; z-index: 999999;"
    " background: conic-gradient(from -45deg at bottom, transparent, #B3001B 1deg 89deg, transparent 90deg) 0 0 / 22px 100% repeat-x, #111111;"
    " border-bottom: 3px solid #111111; }\n"
    "h1, h2, h3, h4 { text-transform: none; letter-spacing: 0.04em; text-shadow: 2px 2px 0 rgba(17,17,17,0.12); }\n"))

THEMES = {"石牆羊皮紙": AOT, "寶寶色": BABY, "薄荷森林": MINT, "海洋藍": OCEAN, "夕陽橘": SUNSET,
          "薰衣草": LAVENDER, "咖啡拿鐵": LATTE, "簡約灰白": MINIMAL,
          "黑紅漫畫網點": MANGA, "熱血速度線": SPEED, "魔法少女星光": SPARKLE, "和風青海波": WAVE, "賽博格線": GRID, "電鋸工業風": SAW}

DEFAULT_THEME = "石牆羊皮紙"


def theme_css(name):
    return THEMES.get(name, THEMES[DEFAULT_THEME])
