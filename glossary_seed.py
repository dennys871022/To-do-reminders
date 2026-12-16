"""
glossary_seed.py
-------------------
越南文詞庫的「種子」：第一次翻譯時自動寫進試算表「Glossary」分頁（來源標成 seed），
之後 AI 翻譯會照這些詞的說法，前後一致。你在網站詞庫改過的永遠優先、不會被這裡蓋掉。

前半是通用工地用語（對照網路上中越營造詞彙，如 工地=công trường、模板=cốp pha、
鷹架=giàn giáo、鋼筋=thép、混凝土=bê tông、泥作=thợ hồ）；
後半是你們現場常出現的派工事項。建議找一位越南籍同事看過，錯的直接在網站詞庫改。
"""

SEED = {
    # --- 通用工地用語 ---
    "工地": "công trường",
    "工區": "khu vực công trường",
    "全工區": "toàn bộ khu vực công trường",
    "鷹架": "giàn giáo",
    "模板": "cốp pha",
    "鋼筋": "thép (cốt thép)",
    "混凝土": "bê tông",
    "泥作": "thợ hồ (xây trát)",
    "樁": "cọc",
    "樁頭": "đầu cọc",
    "排水溝": "rãnh thoát nước",
    "清潔": "dọn vệ sinh",
    "垃圾": "rác",
    "淤泥": "bùn",
    "清淤泥": "nạo vét bùn",
    "帆布": "bạt",
    "支撐": "thanh chống",
    "水平支撐": "thanh chống ngang",
    "土方": "đất đào",
    "餘土": "đất thừa",
    "打除": "đục phá",
    "補土": "đắp thêm đất",
    "檢整": "dọn dẹp, sắp xếp lại",
    # --- 你們現場常見的派工事項 ---
    "樁頭修補": "sửa chữa đầu cọc",
    "支援食藥": "hỗ trợ công trường Thực Dược (FDA)",
    "食藥工地": "công trường Thực Dược (FDA)",
    "工地清潔、檢整": "dọn vệ sinh, dọn dẹp sắp xếp công trường",
    "土方撿垃圾": "nhặt rác khu vực đất đào",
    "B5": "bê tông vỡ loại B5 (xà bần bê tông)",
    "歷建周圍鋪B5": "rải bê tông vỡ loại B5 (xà bần bê tông) xung quanh công trình lịch sử",
    "水平支撐包覆藍色帆布": "bọc bạt xanh cho thanh chống ngang",
    "中間樁餘土清潔": "dọn sạch đất thừa quanh cọc giữa",
    "工區內外排水溝細清(2工)": "dọn sạch kỹ rãnh thoát nước trong và ngoài công trường (2 công)",
    "東側": "phía đông",
    "歷史建物": "công trình lịch sử",
    "行政棟": "tòa nhà hành chính",
}
