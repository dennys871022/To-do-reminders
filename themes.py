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

# 進擊的巨人：羊皮紙底、調查兵團披風的墨綠、血紅、牆壁石灰、金色細線（只用配色與質感，不放任何角色或徽章圖）
AOT = """
/* 進擊的巨人：羊皮紙 E7DFCB／墨綠披風 3F5B3D 2C4030／血紅 8B1E1E／牆壁石灰 8E918B／舊金 B28B3C */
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

THEMES = {"進擊的巨人": AOT, "寶寶色": BABY}
DEFAULT_THEME = "進擊的巨人"


def theme_css(name):
    return THEMES.get(name, THEMES[DEFAULT_THEME])
