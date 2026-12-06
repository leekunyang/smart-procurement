"""Shared vocabulary: product aliases, categories and Chinese number parsing.

ALIASES and CATEGORIES keep the original single-store System 1 behaviour unchanged.
PRODUCT_TERMS is the richer vocabulary used by the System 2 grounding checks.
"""
import re

ALIASES = {
    "P001": ["a4", "影印紙", "paper"], "P002": ["黑色原子筆", "黑筆", "black pen"],
    "P003": ["藍色原子筆", "藍筆", "blue pen"], "P004": ["便利貼", "sticky note"],
    "P005": ["文件夾", "資料夾", "folder"], "P006": ["訂書機", "stapler"],
    "P007": ["膠帶", "tape"], "P008": ["筆記本", "notebook"],
    "P009": ["白板筆", "marker"], "P010": ["長尾夾", "binder clip"],
    "P011": ["標籤紙", "label sheet"], "P012": ["信封", "envelope"],
}
CATEGORIES = {
    "紙類": ["P001", "P004", "P008", "P011", "P012"],
    "書寫用品": ["P002", "P003", "P009"],
    "筆類": ["P002", "P003", "P009"],
    "收納用品": ["P005", "P010"],
    "裝訂用品": ["P006", "P010"],
    "所有文具": list(ALIASES),
}

# System 2 grounding vocabulary. Longer terms win, so "黑色原子筆" never also counts as "原子筆".
PRODUCT_TERMS = {
    "P001": ["a4", "a4紙", "a4影印紙", "影印紙", "列印紙", "印表紙", "copy paper", "printer paper", "a4 paper", "paper"],
    "P002": ["黑色原子筆", "黑原子筆", "黑筆", "黑色筆", "black pen", "black ballpoint"],
    "P003": ["藍色原子筆", "藍原子筆", "藍筆", "藍色筆", "blue pen", "blue ballpoint"],
    "P004": ["便利貼", "便條紙", "sticky note", "post-it", "post it"],
    "P005": ["文件夾", "資料夾", "檔案夾", "folder", "file folder"],
    "P006": ["訂書機", "釘書機", "stapler"],
    "P007": ["透明膠帶", "膠帶", "tape"],
    "P008": ["筆記本", "記事本", "notebook"],
    "P009": ["白板筆", "whiteboard marker", "marker"],
    "P010": ["長尾夾", "binder clip"],
    "P011": ["標籤紙", "label sheet", "label paper", "labels"],
    "P012": ["信封", "信封袋", "envelope"],
}
# A term that could mean several catalog products: ask instead of picking one.
AMBIGUOUS_PRODUCT_TERMS = {
    "原子筆": ["P002", "P003"], "ballpoint pen": ["P002", "P003"], "pen": ["P002", "P003"],
    "夾子": ["P005", "P010"], "clip": ["P005", "P010"],
}
# A bare 筆 is ambiguous, except in counting words such as 幾筆 or 一筆資料.
BARE_PEN = re.compile(r"(?<![幾一二兩三四五六七八九十\d])筆(?![數記資紀錄])")
# Common stationery that is NOT in the simulated catalog: never substitute a catalog item.
UNKNOWN_PRODUCT_TERMS = [
    "3d列印筆", "3d筆", "鉛筆", "自動鉛筆", "橡皮擦", "修正帶", "修正液", "立可白", "剪刀", "美工刀", "直尺",
    "印表機", "影印機", "碳粉", "墨水匣", "墨水", "螢光筆", "計算機", "電腦", "筆電", "咖啡", "手機",
    "訂書針", "釘書針", "膠水", "口紅膠", "迴紋針", "圖釘", "衛生紙", "電池",
    "3d pen", "printer", "pencil", "eraser", "scissors", "laptop", "coffee", "highlighter",
    "glue", "paper clip", "calculator", "toner", "ink", "battery",
]
# A known product name followed by one of these names a different item (白板筆清潔液 is not 白板筆).
ACCESSORY_SUFFIX = re.compile(r"\s*(?:清潔液|清潔劑|補充液|補充墨水|墨水|筆芯|替芯|筆蓋|擦|架|座|台(?![北中南東灣])|"
                              r"cleaner|refills?|holders?|dispensers?|stands?)(?![a-z])")
CATEGORY_TERMS = {
    "紙類": CATEGORIES["紙類"], "紙製品": CATEGORIES["紙類"],
    "書寫用品": CATEGORIES["書寫用品"], "書寫工具": CATEGORIES["書寫用品"], "筆類": CATEGORIES["筆類"],
    "收納用品": CATEGORIES["收納用品"], "裝訂用品": CATEGORIES["裝訂用品"],
    "writing supplies": CATEGORIES["書寫用品"], "paper products": CATEGORIES["紙類"],
}
ALL_PRODUCTS = re.compile(r"(?:所有|全部|每一?項|各項|每種|各種)\s*的?\s*(?:商品|文具|品項|產品|貨品)"
                          r"|all (?:the )?(?:products|items|skus)|every (?:product|item)")
ALL_BRANCHES = re.compile(r"(?:全部|所有|各|每一?家|每間)\s*的?\s*(?:\d+|十)?\s*(?:家|間)?\s*(?:分店|門市|店家|店)"
                          r"|全連鎖|整個連鎖|全公司|(?:\d+|十)\s*家(?:分店|門市)"
                          r"|all (?:the )?(?:\d+ |ten )?(?:branches|stores|shops|locations)"
                          r"|every (?:branch|store)|each (?:branch|store)|chain-wide|across the chain")
REGION_TERMS = {
    "北區": "北區", "北部": "北區", "north region": "北區", "northern": "北區",
    "中區": "中區", "中部": "中區", "central region": "中區", "central": "中區",
    "南區": "南區", "南部": "南區", "south region": "南區", "southern": "南區",
}
CITY_EN = {"台北": "taipei", "新北": "new taipei", "桃園": "taoyuan", "新竹": "hsinchu", "台中": "taichung",
           "嘉義": "chiayi", "台南": "tainan", "高雄": "kaohsiung"}
REGION_EN = {"北區": "North", "中區": "Central", "南區": "South"}


def chinese_number(text):
    text = text.replace(",", "").replace("兩", "二").replace("两", "二").replace("〇", "零")
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    if re.fullmatch(r"\d+(?:\.\d+)?萬", text):
        return float(text[:-1]) * 10000
    if re.fullmatch(r"\d+(?:\.\d+)?k", text):
        return float(text[:-1]) * 1000
    digits = dict(zip("零一二三四五六七八九", range(10)))
    units = {"十": 10, "百": 100, "千": 1000, "萬": 10000}
    total, section, number = 0, 0, 0
    for char in text:
        if char in digits:
            number = digits[char]
        elif char in units:
            unit = units[char]
            if unit == 10000:
                total += (section + number or 1) * unit
                section = 0
            else:
                section += (number or 1) * unit
            number = 0
        else:
            return None
    return total + section + number if text else None
