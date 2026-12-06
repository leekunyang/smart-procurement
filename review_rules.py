"""Deterministic scope review for System 2.

Every product, branch and condition in the planning agent's requirement must be traceable to
the user's words, the previous requirement or the on-screen branch scope. Explicit words win;
anything the rules cannot ground is left to the reviewer agent and marked "not grounded".
"""
from __future__ import annotations

from entities import ground, resolved_branches, resolved_products
from requirement import FIELDS, Requirement, canonical, same_value, unknown_ids

RELEVANT = {
    "summary": ("action", "branch_ids"),
    "inventory": ("action", "branch_ids", "product_ids"),
    "low_stock": ("action", "branch_ids", "product_ids"),
    "quotes": ("action", "product_ids", "deadline_days"),
    "restock": FIELDS,
}
FIELD_LABELS = {
    "action": ("功能", "action"), "branch_ids": ("分店", "branches"), "product_ids": ("商品", "products"),
    "budget": ("預算", "budget"), "deadline_days": ("到貨期限", "deadline"),
    "fill_target": ("補滿目標庫存", "top up to target"), "allow_transfers": ("跨店調貨", "transfers"),
}
ACTION_LABELS = {"summary": ("分店總覽", "branch overview"), "inventory": ("庫存查詢", "stock lookup"),
                 "low_stock": ("缺貨清單", "low-stock list"), "quotes": ("報價比較", "quote comparison"),
                 "restock": ("調貨採購規劃", "restock planning")}
BASIS_LABELS = {"explicit": ("原文", "from your words"), "inherited": ("上一輪需求", "from the previous requirement"),
                "ui_scope": ("上方選擇的分店", "from the branch selected above"), "default": ("預設值", "by default")}


def _all_ids(data):
    return [b["id"] for b in data["branches"]], [p["id"] for p in data["products"]]


def _none_if_all(ids, every):
    return None if ids is not None and set(ids) == set(every) else ids


def id_names(ids, data, lang="zh"):
    """Readable ID list, e.g. "B001 台北信義店、B002 台北中山店"."""
    if ids is None:
        return "全部" if lang == "zh" else "all"
    names = {b["id"]: b["name"] if lang == "zh" else b.get("name_en", b["name"]) for b in data["branches"]}
    for p in data["products"]:
        zh, _, en = p["name"].partition(" / ")
        names[p["id"]] = zh if lang == "zh" else (en or zh)
    return ("、" if lang == "zh" else ", ").join(f"{i} {names.get(i, '(未知)' if lang == 'zh' else '(unknown)')}" for i in ids)


def format_value(field, value, data, lang="zh"):
    zh = lang == "zh"
    if field in ("branch_ids", "product_ids"):
        if value is None:
            return ("全部分店" if field == "branch_ids" else "全部商品") if zh else ("all branches" if field == "branch_ids" else "all products")
        return id_names(value, data, lang)
    if field == "action":
        return ACTION_LABELS.get(value, (value, value))[0 if zh else 1]
    if field == "budget":
        return ("不設上限" if zh else "no cap") if value is None else f"NT${value:,.0f}" if value == int(value) else f"NT${value:,.2f}"
    if field == "deadline_days":
        return f"{value} 天" if zh else f"{value} day{'s' if value != 1 else ''}"
    if field in ("fill_target", "allow_transfers"):
        return ("是" if value else "否") if zh else ("yes" if value else "no")
    return str(value)


def expectations(g, previous, ui_scope, data):
    """Expected value and basis for each field the words, state or UI settle."""
    all_b, all_p = _all_ids(data)
    prev = previous or {}
    followup = bool(previous) and not g["new_topic"] and bool(
        g["followup_marker"] or g["products"]["removed"] or g["products"]["added"]
        or not (g["products"]["mentioned"] or g["branches"]["mentioned"]))
    exp, conflict = {}, None
    if len(g["actions"]) == 1:
        exp["action"] = (g["actions"][0], "explicit")
    elif not g["actions"] and followup:
        exp["action"] = (prev["action"], "inherited")
    products = resolved_products(g, prev.get("product_ids") if followup else None, all_p)
    if products is not None:
        exp["product_ids"] = (_none_if_all(products, all_p), "explicit")
    elif followup:
        exp["product_ids"] = (prev.get("product_ids"), "inherited")
    else:
        exp["product_ids"] = (None, "default")
    branches = resolved_branches(g, all_b)
    if ui_scope:
        if branches is None or set(branches) == set(ui_scope):
            exp["branch_ids"] = (list(ui_scope), "ui_scope")
        else:
            conflict = {"ui": list(ui_scope), "text": branches}
    elif branches is not None:
        exp["branch_ids"] = (_none_if_all(branches, all_b), "explicit")
    elif followup:
        exp["branch_ids"] = (prev.get("branch_ids"), "inherited")
    else:
        exp["branch_ids"] = (None, "default")
    budget, deadline = g["budget"], g["deadline"]
    if budget["cleared"]:
        exp["budget"] = (None, "explicit")
    elif budget["value"] is not None:
        exp["budget"] = (budget["value"], "explicit")
    elif not budget["invalid"]:
        exp["budget"] = (prev.get("budget"), "inherited") if followup else (None, "default")
    if deadline["value"] is not None:
        exp["deadline_days"] = (deadline["value"], "explicit")
    elif not deadline["invalid"]:
        exp["deadline_days"] = (prev.get("deadline_days", 7), "inherited") if followup else (7, "default")
    for field, word, default in (("fill_target", g["fill_target"], False), ("allow_transfers", g["allow_transfers"], True)):
        if word is not None:
            exp[field] = (word, "explicit")
        else:
            exp[field] = (prev.get(field, default), "inherited") if followup else (default, "default")
    return exp, followup, conflict


def _suggest(proposal, exp, previous):
    """Proposal with every grounded expectation applied; None if no action is known."""
    base = dict(proposal or {})
    if "action" not in base:
        action = exp.get("action", (None,))[0] or (previous or {}).get("action")
        if not action:
            return None
        base["action"] = action
    for field, (value, _basis) in exp.items():
        base[field] = value
    try:
        return Requirement.model_validate(base).model_dump()
    except ValueError:
        return None


def _option(key, zh, en, requirement):
    return {"id": key, "label_zh": zh, "label_en": en, "requirement": requirement}


def review_scope(text, proposal, previous, ui_scope, data, planner_mode="new"):
    """Check a proposed requirement. Verdict: pass, revise (agent must fix) or clarify (ask user)."""
    g = ground(text, data)
    exp, followup, conflict = expectations(g, previous, ui_scope, data)
    issues, checks = [], []
    proposal = canonical(proposal, data) if proposal else None
    suggestion = _suggest(proposal, exp, previous)

    def issue(code, severity, field, zh, en, **extra):
        issues.append({"code": code, "severity": severity, "field": field, "message_zh": zh, "message_en": en,
                       "source": "rules", **extra})

    unknown_b = g["branches"]["unknown_ids"]
    if unknown_b:
        others = suggestion and suggestion.get("branch_ids") and g["branches"]["included"]
        issue("UNKNOWN_BRANCH", "clarify", "branch_ids",
              f"找不到分店 {'、'.join(unknown_b)}。系統不會改用其他分店，請使用 B001–B010 或完整店名。",
              f"Branch {', '.join(unknown_b)} does not exist. No other branch is substituted; use B001–B010 or a full branch name.",
              options=[_option("known_only", "只查已辨識的分店", "Only the recognised branches", suggestion)] if others else [])
    unknown_p = g["products"]["unknown_ids"] + g["products"]["unknown_terms"]
    if unknown_p:
        known = g["products"]["included"]
        issue("UNKNOWN_PRODUCT", "clarify", "product_ids",
              f"商品資料中沒有「{'、'.join(unknown_p)}」。系統不會用其他商品代替。",
              f"“{', '.join(unknown_p)}” is not in the product catalog. No other product is substituted.",
              options=[_option("known_only", f"只處理 {id_names(known, data)}", f"Only {id_names(known, data, 'en')}",
                               {**suggestion, "product_ids": known})] if known and suggestion else [])
    for amb in g["products"]["ambiguous"]:
        base = g["products"]["included"]
        options = [_option(c, id_names([c], data), id_names([c], data, "en"), {**suggestion, "product_ids": base + [c]})
                   for c in amb["candidates"]] if suggestion else []
        issue("AMBIGUOUS_PRODUCT", "clarify", "product_ids",
              f"「{amb['term']}」可能是 {id_names(amb['candidates'], data)}，請選擇。",
              f"“{amb['term']}” could mean {id_names(amb['candidates'], data, 'en')}. Please choose.", options=options)
    for amb in g["branches"]["ambiguous"]:
        options = [_option(c, id_names([c], data), id_names([c], data, "en"), {**suggestion, "branch_ids": [c]})
                   for c in amb["candidates"]] if suggestion else []
        issue("AMBIGUOUS_BRANCH", "clarify", "branch_ids",
              f"「{amb['term']}」可能是 {id_names(amb['candidates'], data)}，請選擇。",
              f"“{amb['term']}” could mean {id_names(amb['candidates'], data, 'en')}. Please choose.", options=options)
    if conflict:
        union = [b["id"] for b in data["branches"] if b["id"] in conflict["ui"] or b["id"] in conflict["text"]]
        options = [_option("ui", f"使用上方選擇：{id_names(conflict['ui'], data)}", f"Use the selection above: {id_names(conflict['ui'], data, 'en')}",
                           {**suggestion, "branch_ids": conflict["ui"]}),
                   _option("text", f"改用問題中的：{id_names(conflict['text'], data)}", f"Use the branches in my question: {id_names(conflict['text'], data, 'en')}",
                           {**suggestion, "branch_ids": _none_if_all(conflict["text"], _all_ids(data)[0])}),
                   _option("both", f"兩者都查：{id_names(union, data)}", f"Both: {id_names(union, data, 'en')}",
                           {**suggestion, "branch_ids": _none_if_all(union, _all_ids(data)[0])})] if suggestion else []
        issue("UI_SCOPE_CONFLICT", "clarify", "branch_ids",
              f"上方選擇的分店是 {id_names(conflict['ui'], data)}，但問題提到 {id_names(conflict['text'], data)}。系統不會默默換店，請確認。",
              f"The branch selected above is {id_names(conflict['ui'], data, 'en')}, but the question names "
              f"{id_names(conflict['text'], data, 'en')}. Please confirm; the system will not switch silently.", options=options)
    for field, part in (("deadline_days", g["deadline"]), ("budget", g["budget"])):
        if part["invalid"]:
            issue("INVALID_CONDITION", "clarify", field,
                  f"條件「{part['invalid']}」無效：預算須為 0–1,000,000 元，期限須為 1–90 的整數天數。",
                  f"Condition “{part['invalid']}” is invalid: budget must be 0–1,000,000 TWD and the deadline 1–90 whole days.")

    clarifying = any(i["severity"] == "clarify" for i in issues)
    if proposal is None:
        clear_request = len(g["actions"]) == 1 and (g["products"]["mentioned"] or g["branches"]["mentioned"])
        if planner_mode in ("help", "clarify") and clear_request and not clarifying:
            issue("MISSED_REQUEST", "revise", "action",
                  f"原文是明確的「{ACTION_LABELS[g['actions'][0]][0]}」需求，提案卻沒有可執行的需求。",
                  f"The words ask for a {ACTION_LABELS[g['actions'][0]][1]}, but the proposal has no executable requirement.")
    else:
        bad = unknown_ids(proposal, data)
        if bad:
            issue("INVALID_ID", "revise", "branch_ids" if bad[0].startswith("B") else "product_ids",
                  f"提案使用了資料中不存在的編號 {'、'.join(bad)}。", f"The proposal uses IDs that are not in the data: {', '.join(bad)}.")
        action = (exp.get("action") or (proposal["action"],))[0]
        for field in FIELDS:
            relevant = field in RELEVANT[action] or field in RELEVANT[proposal["action"]]
            if field not in exp:
                checks.append({"field": field, "status": "not_grounded"})
                continue
            if not relevant:
                checks.append({"field": field, "status": "not_applicable"})
                continue
            value, basis = exp[field]
            got = proposal[field]
            if same_value(field, got, value):
                checks.append({"field": field, "status": "ok", "basis": basis})
                continue
            checks.append({"field": field, "status": "issue", "basis": basis, "expected": value, "got": got})
            label_zh, label_en = FIELD_LABELS[field]
            basis_zh, basis_en = BASIS_LABELS[basis]
            detail_zh = f"依{basis_zh}應為「{format_value(field, value, data)}」，提案為「{format_value(field, got, data)}」"
            detail_en = f"expected “{format_value(field, value, data, 'en')}” ({basis_en}), but the proposal has “{format_value(field, got, data, 'en')}”"
            if field in ("branch_ids", "product_ids"):
                every = _all_ids(data)[0 if field == "branch_ids" else 1]
                want, have = set(value or every), set(got or every)
                missing, extra = [i for i in every if i in want - have], [i for i in every if i in have - want]
                if missing:
                    detail_zh += f"；缺少 {id_names(missing, data)}"
                    detail_en += f"; missing {id_names(missing, data, 'en')}"
                if extra:
                    detail_zh += f"；多出 {id_names(extra, data)}"
                    detail_en += f"; extra {id_names(extra, data, 'en')}"
            if basis in ("explicit", "ui_scope"):
                code = {"branch_ids": "BRANCH_MISMATCH", "product_ids": "PRODUCT_MISMATCH", "action": "ACTION_MISMATCH"}.get(field, "CONDITION_MISMATCH")
                zh, en = f"{label_zh}與原文不符：{detail_zh}。", f"The {label_en} do not match the request: {detail_en}."                     if label_en in ("branches", "products") else f"The {label_en} does not match the request: {detail_en}."
            elif basis == "inherited":
                code = "UNREQUESTED_CHANGE"
                zh = f"追問沒有提到{label_zh}，不應更改：{detail_zh}。"
                en = f"The follow-up does not mention the {label_en}, so it must not change: {detail_en}."
            else:
                code = "UNSUPPORTED_VALUE"
                zh = f"原文沒有提供{label_zh}的依據：{detail_zh}。"
                en = f"Nothing in the request supports this {label_en}: {detail_en}."
            issue(code, "revise", field, zh, en, expected=value, got=got, basis=basis)
    verdict = "clarify" if any(i["severity"] == "clarify" for i in issues) else "revise" if issues else "pass"
    return {"verdict": verdict, "issues": issues, "checks": checks, "followup": followup,
            "expected": {k: {"value": v, "basis": b} for k, (v, b) in exp.items()},
            "suggestion": suggestion, "grounding": g, "ui_scope": ui_scope, "scope_conflict": conflict}
