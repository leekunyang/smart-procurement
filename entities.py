"""Deterministic grounding: what a chain request states explicitly.

The System 2 reviewer compares the planning agent's structured requirement with these
facts. Grounding only reports what the words support; it never guesses a substitute.
Anything it cannot recognise is left to the agents and is shown as "not grounded".
"""
from __future__ import annotations

import re
import unicodedata

from lexicon import (ALL_BRANCHES, ALL_PRODUCTS, AMBIGUOUS_PRODUCT_TERMS, BARE_PEN, CATEGORY_TERMS, CITY_EN,
                     PRODUCT_TERMS, REGION_TERMS, UNKNOWN_PRODUCT_TERMS, chinese_number,
                     ACCESSORY_SUFFIX)

EN_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
              "ten": 10, "fourteen": 14, "thirty": 30}
NUMBER = (r"(\d[\d,]*(?:\.\d+)?\s*(?:萬|k)?|[零〇一二兩两三四五六七八九十百千萬]+"
          r"|(?<![a-z])(?:one|two|three|four|five|six|seven|eight|nine|ten|fourteen|thirty)(?![a-z]))")
DELIMITERS = "，,。；;！!？?\n"
EXCLUDE_START = re.compile(r"除了|除去|排除|不含|不包括|不包含|扣掉|扣除|except(?: for)?|excluding|other than|besides|apart from")
EXCLUDE_END = re.compile(r"以外|之外|[，,。；;！!？?]")
REMOVE_BEFORE = re.compile(r"(?:不要|不用|移除|去掉|拿掉|刪掉|刪除|扣掉|排除|取消|remove|drop|without|exclude)\s*(?:the\s+)?$")
ADD_BEFORE = re.compile(r"(?:再加|加上|也加|增加|加入|追加|另外加|多加|add|plus|also include)\s*(?:the\s+)?$")
NEGATED_SUBSTITUTE = re.compile(r"(?:不能|不要|不可|不准|別|勿|不得)\s*(?:換成|替換成?|改成|代替|取代|用)\s*$"
                                r"|(?:instead of|rather than|not)\s+$")


def _words(zh=(), en=()):
    """Chinese alternatives match anywhere; English words need letter boundaries."""
    parts = list(zh) + [r"(?<![a-z])" + w + r"(?![a-z])" for w in en]
    return re.compile("|".join(parts))


# "不要" alone is not a follow-up marker: "幫 B002 補文件夾，不要調貨" is a fresh request.
FOLLOWUP = _words([r"^(?:那|那麼|再|也|改|換|還有|另外|然後|只要)", "改成", "改為", "改到", "改一下", r"(?<!不要)(?<!不能)(?<!不可)換成", "調整",
                   r"呢[？?]?\s*$", "剛剛", "剛才", "上面", "之前", "前面", "這些", "那些", "同樣", "一樣",
                   r"^(?:what about|how about|and|also|then)(?![a-z])"],
                  ["instead", "change", "same", "those", "these", "them", "previous", "update", "make it", "switch"])

NEW_TOPIC = re.compile(r"新需求|重新開始|另一個問題|換個問題|new request|start over|new question")
ACTIONS = {
    "summary": _words(["總覽", "概況", "營運狀況", "整體狀況"], ["overview", "summary", "dashboard"]),
    "low_stock": _words(["缺貨", "待補", "低於安全庫存", "低庫存", "庫存不足", "需要補貨"],
                        ["out of stock", "low stock", "below safety", "shortages?"]),
    "inventory": _words(["庫存", "存量", "還有多少", "剩多少", "剩下"], ["inventory", "stock", "stock levels?"]),
    "quotes": _words(["報價", "供應商", "單價", "價格", "多少錢", "價錢", "比價"], ["quotes?", "prices?", "suppliers?", "vendors?"]),
    "restock": _words(["補貨", "補滿", "補足", "補齊", "調貨", "採購", "規劃", "方案", "進貨", "訂貨"],
                      ["restock", "replenish", "top up", "transfers?", "purchase", "procure", "reorder", "plan"]),
}
BUDGET_PATTERNS = [
    re.compile(r"(?:預算|budget|上限|最多花|不超過|台幣|新台幣|nt\$|twd|ntd)\s*(?:是|為|改成|改為|改到|調整為|調到|設為|設定為|of|is|to|:|：)?\s*"
               r"(?:nt\$|\$)?\s*" + NUMBER + r"\s*(?:元|塊|圓|dollars?|ntd|twd)?"),
    re.compile(r"(?<![a-z\d.])" + NUMBER + r"\s*(?:元|塊錢|塊|圓|dollars?|ntd|twd)"),
    re.compile(r"(?:nt\$|\$)\s*" + NUMBER),
]
DAY_PATTERN = re.compile(r"(?<![a-z\d.])" + NUMBER + r"\s*(?:個)?\s*(?:天|日|days?)")
WEEK_PATTERN = re.compile(r"(一|兩|二|1|2)\s*(?:個)?\s*(?:週|周|星期|禮拜|weeks?)|\ba week\b|two weeks")
BUDGET_CLEARED = re.compile(r"不限預算|預算不限|取消預算|沒有預算|無預算|預算無上限|不設預算|預算不設限|預算拿掉|不要預算"
                            r"|no budget|without (?:a )?budget|unlimited budget|remove the budget|no spending limit")
DEADLINE_CLEARED = re.compile(r"不限交期|交期不限|不限期限|不急|取消期限|取消交期|沒有期限|no deadline|any ?time|whenever")
FILL_FALSE = re.compile(r"不用補滿|不必補滿|不需要補滿|只補到安全|只補安全|不要補滿|no need to top up|don't top up")
FILL_TRUE = re.compile(r"補滿|補足|補齊|補到目標|補至目標|補到滿|top(?:ped)? up|fill (?:it |them )?up|to (?:the )?target")
NO_TRANSFER = re.compile(r"不要調貨|不調貨|不能調貨|禁止調貨|不用調貨|別調貨|不要跨店|不跨店|只能採購|僅採購|只採購|只要採購|直接採購|全部採購"
                         r"|no transfers?|without transfers?|purchase only|only purchase|buy only|don't transfer|do not transfer")
YES_TRANSFER = re.compile(r"可以調貨|允許調貨|要調貨|跨店調貨|優先調貨|先調貨|用調貨|allow transfers?|use transfers?|with transfers?|transfer from")


def normalize(text):
    text = unicodedata.normalize("NFKC", text or "").lower().replace("臺", "台")
    return re.sub(r"\s+", " ", text).strip()


def _term_pattern(term):
    escaped = re.escape(term)
    if term.isascii():
        # English terms need word boundaries and allow a plural suffix.
        return re.compile(r"(?<![a-z0-9])" + escaped + r"(?:s|es)?(?![a-z0-9])")
    return re.compile(escaped)


def branch_terms(branches):
    """Terms from the branch data: IDs, names, short names, cities, regions."""
    terms, short_names = [], {}
    regions = set(REGION_TERMS) | {r for r in REGION_TERMS.values()}
    for b in branches:
        name, city = b["name"], b.get("city", "")
        district = name.removeprefix(city).removesuffix("店")
        terms += [(name, "branch", [b["id"]]), (name.removesuffix("店"), "branch", [b["id"]])]
        short_names.setdefault(district + "店", []).append(b["id"])
        if district not in regions and len(district) >= 2:
            short_names.setdefault(district, []).append(b["id"])
        if b.get("name_en"):
            english = b["name_en"].lower()
            terms.append((english, "branch", [b["id"]]))
            district_en = english.rsplit(" ", 1)[-1]
            if district_en not in ("north", "east", "west", "south", "central"):
                short_names.setdefault(district_en, []).append(b["id"])
    for term, ids in short_names.items():
        if term in {b.get("name_en", "").lower() for b in branches}:
            continue
        # Districts that two branches share (東區店) must be clarified, not guessed.
        terms.append((term.lower(), "branch" if len(ids) == 1 else "branch_ambiguous", ids))
    cities = {}
    for b in branches:
        if b.get("city"):
            cities.setdefault(b["city"], []).append(b["id"])
    for city, ids in cities.items():
        terms += [(city, "city", ids), (city + "市", "city", ids)]
        if city in CITY_EN:
            terms.append((CITY_EN[city], "city", ids))
    for term, region in REGION_TERMS.items():
        ids = [b["id"] for b in branches if b["region"] == region]
        terms.append((term, "region", ids))
    return terms


def product_terms():
    terms = [(t, "product", [pid]) for pid, words in PRODUCT_TERMS.items() for t in words]
    terms += [(t, "product_ambiguous", ids) for t, ids in AMBIGUOUS_PRODUCT_TERMS.items()]
    terms += [(t, "category", ids) for t, ids in CATEGORY_TERMS.items()]
    terms += [(t, "product_unknown", []) for t in UNKNOWN_PRODUCT_TERMS]
    return terms


def _matches(text, terms):
    """Longest-first, non-overlapping term matches in text order."""
    found = []
    for term, kind, value in terms:
        for m in _term_pattern(term).finditer(text):
            found.append((m.start(), m.end(), kind, value, term))
            accessory = ACCESSORY_SUFFIX.match(text, m.end()) if kind in ("product", "product_ambiguous") else None
            if accessory:
                found.append((m.start(), accessory.end(), "product_unknown", [], text[m.start():accessory.end()]))
    for m in re.finditer(r"(?<![a-z0-9])([bp])(\d{3})(?![0-9])", text):
        found.append((m.start(), m.end(), "id_" + m[1], [m[0].upper()], m[0]))
    for m in BARE_PEN.finditer(text):
        found.append((m.start(), m.end(), "product_ambiguous", AMBIGUOUS_PRODUCT_TERMS["原子筆"] + ["P009"], "筆"))
    found.sort(key=lambda f: (-(f[1] - f[0]), f[0]))
    taken, accepted = [], []
    for match in found:
        if any(match[0] < end and start < match[1] for start, end in taken):
            continue
        taken.append((match[0], match[1]))
        accepted.append(match)
    return sorted(accepted)


def _clause_before(text, start, limit=12):
    """Words immediately before a match, cut at the previous clause delimiter."""
    window = text[max(0, start - limit):start]
    for d in DELIMITERS:
        window = window.rsplit(d, 1)[-1]
    return window


def _exclusion_spans(text):
    spans = []
    for m in EXCLUDE_START.finditer(text):
        end = EXCLUDE_END.search(text, m.end())
        spans.append((m.start(), end.start() if end else len(text)))
    return spans


def _number(raw):
    raw = raw.replace(" ", "")
    return EN_NUMBERS.get(raw, chinese_number(raw))


def _conditions(text):
    budget = {"value": None, "mentioned": False, "cleared": bool(BUDGET_CLEARED.search(text)), "invalid": None, "evidence": None}
    if not budget["cleared"]:
        for pattern in BUDGET_PATTERNS:
            m = pattern.search(text)
            if m:
                value = _number(m[1])
                budget.update(mentioned=True, evidence=m[0].strip())
                if value is None or value < 0 or value > 1000000:
                    budget["invalid"] = m[0].strip()
                else:
                    budget["value"] = float(value)
                break
    else:
        budget["mentioned"] = True
    deadline = {"value": None, "mentioned": False, "cleared": bool(DEADLINE_CLEARED.search(text)), "invalid": None, "evidence": None}
    week = WEEK_PATTERN.search(text)
    day = DAY_PATTERN.search(text)
    if deadline["cleared"]:
        deadline.update(mentioned=True, value=7)
    elif day:
        value = _number(day[1])
        deadline.update(mentioned=True, evidence=day[0].strip())
        if value is None or value != int(value) or not 1 <= value <= 90:
            deadline["invalid"] = day[0].strip()
        else:
            deadline["value"] = int(value)
    elif week:
        weeks = 2 if week[0] in ("two weeks",) or (week[1] or "") in ("兩", "二", "2") else 1
        deadline.update(mentioned=True, value=7 * weeks, evidence=week[0].strip())
    elif re.search(r"明天|tomorrow", text):
        deadline.update(mentioned=True, value=1, evidence="明天")
    elif "後天" in text:
        deadline.update(mentioned=True, value=2, evidence="後天")
    fill = False if FILL_FALSE.search(text) else True if FILL_TRUE.search(text) else None
    transfers = False if NO_TRANSFER.search(text) else True if YES_TRANSFER.search(text) else None
    return budget, deadline, fill, transfers


def ground(text, data):
    """Return the explicit facts in `text`, resolved against the chain snapshot `data`."""
    t = normalize(text)
    # Same offsets as t, original letter case: shown back to the user in clarifications.
    shown = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text or "").replace("臺", "台")).strip()
    if len(shown) != len(t):
        shown = t
    branches = data["branches"]
    branch_ids = [b["id"] for b in branches]
    product_ids = [p["id"] for p in data["products"]]
    exclusions = _exclusion_spans(t)
    g_products = {"included": [], "removed": [], "added": [], "all": bool(ALL_PRODUCTS.search(t)),
                  "evidence": {}, "ambiguous": [], "unknown_terms": [], "unknown_ids": [], "categories": []}
    g_branches = {"included": [], "excluded": [], "all": bool(ALL_BRANCHES.search(t)), "evidence": {},
                  "ambiguous": [], "unknown_ids": [], "cities": [], "regions": []}
    for start, end, kind, value, term in _matches(t, product_terms() + branch_terms(branches)):
        before = _clause_before(t, start)
        excluded = any(s <= start < e for s, e in exclusions) or bool(re.match(r"\s*(?:以外|之外)", t[end:]))
        if kind == "id_b":
            if value[0] not in branch_ids:
                g_branches["unknown_ids"].append(value[0])
            elif excluded:
                g_branches["excluded"].append(value[0])
            else:
                g_branches["included"].append(value[0])
                g_branches["evidence"][value[0]] = term.upper()
            continue
        if kind in ("branch", "city", "region"):
            target = g_branches["excluded"] if excluded else g_branches["included"]
            target.extend(value)
            if not excluded:
                for bid in value:
                    g_branches["evidence"].setdefault(bid, term)
                if kind == "city":
                    g_branches["cities"].append(term)
                if kind == "region":
                    g_branches["regions"].append(term)
            continue
        if kind == "branch_ambiguous":
            g_branches["ambiguous"].append({"term": term, "candidates": value})
            continue
        # Product mentions: a negated substitution ("不能換成原子筆") is not a request.
        if NEGATED_SUBSTITUTE.search(before):
            continue
        if kind == "product_unknown":
            g_products["unknown_terms"].append(shown[start:end])
            continue
        if kind == "id_p":
            if value[0] not in product_ids:
                g_products["unknown_ids"].append(value[0])
                continue
            value = [value[0]]
        if kind == "product_ambiguous":
            if not excluded and not REMOVE_BEFORE.search(before):
                g_products["ambiguous"].append({"term": term, "candidates": value})
            continue
        if kind == "category":
            g_products["categories"].append(term)
        if excluded or REMOVE_BEFORE.search(before):
            g_products["removed"].extend(value)
        elif ADD_BEFORE.search(before):
            g_products["added"].extend(value)
        else:
            g_products["included"].extend(value)
        for pid in value:
            g_products["evidence"].setdefault(pid, term)
    for group in (g_products, g_branches):
        for key in ("included", "removed", "added", "excluded", "unknown_ids"):
            if key in group:
                group[key] = list(dict.fromkeys(group[key]))
    order_p = {pid: i for i, pid in enumerate(product_ids)}
    order_b = {bid: i for i, bid in enumerate(branch_ids)}
    for key in ("included", "removed", "added"):
        g_products[key].sort(key=order_p.get)
    for key in ("included", "excluded"):
        g_branches[key].sort(key=order_b.get)
    # An "all products" phrase is redundant when specific products are named.
    g_products["all"] = g_products["all"] and not g_products["included"]
    budget, deadline, fill, transfers = _conditions(t)
    actions = [name for name, pattern in ACTIONS.items() if pattern.search(t)]
    g_products["mentioned"] = bool(g_products["included"] or g_products["removed"] or g_products["added"] or g_products["all"])
    g_branches["mentioned"] = bool(g_branches["included"] or g_branches["excluded"] or g_branches["all"])
    return {"text": t, "products": g_products, "branches": g_branches, "budget": budget, "deadline": deadline,
            "fill_target": fill, "allow_transfers": transfers, "actions": actions,
            "followup_marker": bool(FOLLOWUP.search(t)), "new_topic": bool(NEW_TOPIC.search(t))}


def resolved_branches(g, all_ids):
    """Branch set the words ask for: list, all_ids for "all", or None when not mentioned."""
    b = g["branches"]
    if b["included"]:
        return [i for i in all_ids if i in b["included"] and i not in b["excluded"]]
    if b["all"] or b["excluded"]:
        return [i for i in all_ids if i not in b["excluded"]]
    return None


def resolved_products(g, previous, all_ids):
    """Product set the words ask for, applying add/remove edits to the previous scope."""
    p = g["products"]
    base = list(previous) if previous else list(all_ids)
    if p["included"]:
        chosen = [i for i in all_ids if i in p["included"] or i in p["added"]]
        if p["added"] and previous:
            chosen = [i for i in all_ids if i in previous or i in chosen]
        return [i for i in chosen if i not in p["removed"]]
    if p["added"]:
        return [i for i in all_ids if i in base or i in p["added"]] if previous else [i for i in all_ids if i in p["added"]]
    if p["removed"]:
        return [i for i in all_ids if i in base and i not in p["removed"]]
    if p["all"]:
        return list(all_ids)
    return None
