"""Independent result verification for System 2.

Rechecks a tool result against the same source snapshot: quotes, amounts, budget, MOQ,
lead times, transfer surplus, stock balances and scope. It never repairs a result.
"""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal

from core import money


class Checks:
    def __init__(self):
        self.items = []

    def add(self, key, label_zh, label_en, ok, detail_zh="", detail_en=""):
        self.items.append({"id": key, "label_zh": label_zh, "label_en": label_en, "ok": bool(ok),
                           "detail_zh": "" if ok else detail_zh, "detail_en": "" if ok else detail_en})
        return ok


def _scope(args, data):
    branches = args.get("branch_ids") or [b["id"] for b in data["branches"]]
    products = args.get("product_ids") or [p["id"] for p in data["products"]]
    return branches, products


def _verify_plan(args, result, data, c):
    regions = {b["id"]: b["region"] for b in data["branches"]}
    stock = {(r["branch_id"], r["product_id"]): r for r in data["inventory"]}
    quotes = {(q["product_id"], q["supplier_id"]): q for q in data["quotes"]}
    req_b, req_p = _scope(args, data)
    deadline = args.get("deadline_days", 7)
    budget = args.get("budget")
    fill, allow = args.get("fill_target", False), args.get("allow_transfers", True)
    transfers, purchases = result.get("transfers", []), result.get("purchases", [])
    balances, unmet = result.get("balances", []), result.get("unmet_needs", [])

    in_scope = all(t["to_branch"] in req_b and t["product_id"] in req_p for t in transfers) and \
        all(p["branch_id"] in req_b and p["product_id"] in req_p for p in purchases) and \
        all(b["branch_id"] in req_b and b["product_id"] in req_p for b in balances)
    c.add("scope", "需求範圍", "Requested scope", in_scope and set(result.get("branch_ids", [])) == set(req_b),
          "建議包含未要求的分店或商品。", "The plan includes branches or products that were not requested.")
    c.add("transfer_permission", "調貨設定", "Transfer setting", allow or not transfers,
          "要求不調貨，結果卻有調貨。", "Transfers were not allowed but the plan contains transfers.")

    outbound = defaultdict(int)
    bad_transfer = []
    for t in transfers:
        days = 1 if regions.get(t["from_branch"]) == regions.get(t["to_branch"]) else 2
        if t["from_branch"] == t["to_branch"] or type(t["quantity"]) is not int or t["quantity"] <= 0 \
                or t["lead_days"] != days or t["lead_days"] > deadline:
            bad_transfer.append(f"{t['from_branch']}→{t['to_branch']} {t['product_id']}")
        outbound[(t["from_branch"], t["product_id"])] += t["quantity"]
    c.add("transfer_rules", "調貨天數與期限", "Transfer lead time and deadline", not bad_transfer,
          "調貨不符天數或期限：" + "、".join(bad_transfer), "Transfers break lead-time rules: " + ", ".join(bad_transfer))
    over = [f"{b} {p}" for (b, p), qty in outbound.items()
            if (b, p) not in stock or qty > max(0, stock[(b, p)]["stock"] - stock[(b, p)]["target_stock"])]
    c.add("donor_surplus", "調出店保留目標庫存", "Donors keep their target stock", not over,
          "調出量超過可調餘量：" + "、".join(over), "Transfers exceed the donor surplus: " + ", ".join(over))

    bad_quote, bad_moq, bad_math, late = [], [], [], []
    total = Decimal(0)
    for p in purchases:
        q = quotes.get((p["product_id"], p["supplier_id"]))
        label = f"{p['branch_id']} {p['product_id']}/{p['supplier_id']}"
        if q is None or money(p["unit_price"]) != money(q["unit_price"]) or p["lead_days"] != q["lead_days"]:
            bad_quote.append(label)
            continue
        if type(p["quantity"]) is not int or p["quantity"] < q["moq"]:
            bad_moq.append(f"{label} ({p['quantity']} < {q['moq']})")
        subtotal = money(q["unit_price"]) * p["quantity"]
        if money(p["subtotal"]) != subtotal:
            bad_math.append(f"{label}: {p['subtotal']} ≠ {subtotal}")
        if q["lead_days"] > deadline:
            late.append(label)
        total += subtotal
    c.add("quotes", "報價來源與單價", "Quote source and unit price", not bad_quote,
          "找不到相符的來源報價：" + "、".join(bad_quote), "No matching source quote: " + ", ".join(bad_quote))
    c.add("moq", "最低訂購量", "Minimum order quantity", not bad_moq,
          "低於最低訂購量：" + "、".join(bad_moq), "Below MOQ: " + ", ".join(bad_moq))
    c.add("subtotals", "小計金額", "Line subtotals", not bad_math, "小計錯誤：" + "、".join(bad_math), "Wrong subtotal: " + ", ".join(bad_math))
    c.add("deadline", "採購交期", "Supplier lead time", not late, "超過到貨期限：" + "、".join(late), "Later than the deadline: " + ", ".join(late))
    declared = money(result.get("purchase_total", 0))
    c.add("total", "採購總額", "Purchase total", declared == total,
          f"總額 {declared} 與明細加總 {total} 不符。", f"Total {declared} differs from the line sum {total}.")
    if budget is not None:
        cap = money(budget)
        c.add("budget", "預算上限", "Budget cap", total <= cap and money(result.get("remaining_budget", -1)) == cap - total,
              f"採購 {total} 超出預算 {cap} 或餘額錯誤。", f"Purchases {total} exceed the budget {cap} or the remainder is wrong.")

    threshold = "target_stock" if fill else "safety_stock"
    needed = {(b, p) for b in req_b for p in req_p if stock[(b, p)]["stock"] < stock[(b, p)][threshold]}
    listed = {(b["branch_id"], b["product_id"]) for b in balances}
    c.add("coverage", "需補項目完整", "Every need is covered", needed == listed,
          f"需補 {len(needed)} 筆，方案列出 {len(listed)} 筆。", f"{len(needed)} needs exist but the plan lists {len(listed)}.")
    inflow, bought = defaultdict(int), defaultdict(int)
    for t in transfers:
        inflow[(t["to_branch"], t["product_id"])] += t["quantity"]
    for p in purchases:
        bought[(p["branch_id"], p["product_id"])] += p["quantity"]
    wrong = [f"{b['branch_id']} {b['product_id']}" for b in balances
             if b["stock_before"] != stock[(b["branch_id"], b["product_id"])]["stock"]
             or b["transferred_in"] != inflow[(b["branch_id"], b["product_id"])]
             or b["purchased"] != bought[(b["branch_id"], b["product_id"])]
             or b["stock_after"] != b["stock_before"] + b["transferred_in"] + b["purchased"]]
    c.add("balances", "補貨後庫存守恆", "Stock balance arithmetic", not wrong,
          "庫存加總不一致：" + "、".join(wrong), "Inconsistent balances: " + ", ".join(wrong))
    expected_unmet = {(b["branch_id"], b["product_id"]): b["target_stock"] - b["stock_after"]
                      for b in balances if b["stock_after"] < b["target_stock"]}
    reported = {(u["branch_id"], u["product_id"]): u["quantity"] for u in unmet}
    c.add("unmet", "未補足項目", "Unmet needs", expected_unmet == reported,
          "未補足清單與庫存缺口不符。", "The unmet list does not match the remaining gaps.")
    status = "partial" if unmet and (transfers or purchases) else "unavailable" if unmet else "full"
    c.add("status", "完成狀態", "Completion status", result.get("status") == status,
          f"狀態應為 {status}。", f"Status should be {status}.")
    c.add("read_only", "未執行任何下單", "Nothing executed", result.get("executed") is False,
          "結果宣稱已執行。", "The result claims it was executed.")


def _verify_inventory(args, result, data, c):
    stock = {(r["branch_id"], r["product_id"]): r for r in data["inventory"]}
    req_b, req_p = _scope(args, data)
    low = args.get("low_stock_only", False)
    expected = {(b, p) for b in req_b for p in req_p if not low or stock[(b, p)]["stock"] < stock[(b, p)]["safety_stock"]}
    got = {(r["branch_id"], r["product_id"]) for r in result.get("rows", [])}
    c.add("scope", "查詢範圍完整", "Complete query scope", expected == got,
          f"應有 {len(expected)} 筆，實際 {len(got)} 筆。", f"Expected {len(expected)} rows, got {len(got)}.")
    wrong = [f"{r['branch_id']} {r['product_id']}" for r in result.get("rows", [])
             if (r["branch_id"], r["product_id"]) not in stock
             or any(r[k] != stock[(r["branch_id"], r["product_id"])][k] for k in ("stock", "safety_stock", "target_stock"))]
    c.add("values", "庫存數字與來源一致", "Stock values match the source", not wrong,
          "與來源不同：" + "、".join(wrong), "Differs from source: " + ", ".join(wrong))


def _verify_summary(args, result, data, c):
    req_b, _ = _scope(args, data)
    rows = {r["branch_id"]: r for r in result.get("branches", [])}
    c.add("scope", "分店範圍完整", "Complete branch scope", set(rows) == set(req_b),
          "分店清單與要求不同。", "The branch list differs from the request.")
    wrong = []
    for bid in req_b:
        items = [r for r in data["inventory"] if r["branch_id"] == bid]
        expected = {"low_stock_skus": sum(r["stock"] < r["safety_stock"] for r in items),
                    "out_of_stock_skus": sum(r["stock"] == 0 for r in items),
                    "stock_units": sum(r["stock"] for r in items)}
        if bid in rows and any(rows[bid][k] != v for k, v in expected.items()):
            wrong.append(bid)
    c.add("values", "缺貨與庫存計數", "Low-stock and stock counts", not wrong,
          "計數與來源不同：" + "、".join(wrong), "Counts differ from source: " + ", ".join(wrong))


def _verify_quotes(args, result, data, c):
    _, req_p = _scope(args, data)
    deadline = args.get("deadline_days")
    source = {pid: {(q["supplier_id"], str(money(q["unit_price"])), q["lead_days"], q["moq"]) for q in data["quotes"]
                    if q["product_id"] == pid and (deadline is None or q["lead_days"] <= deadline)} for pid in req_p}
    got = defaultdict(set)
    for r in result.get("rows", []):
        got[r["product_id"]].add((r["supplier_id"], str(money(r["unit_price"])), r["lead_days"], r["moq"]))
    wrong = [pid for pid in req_p if source[pid] != got.get(pid, set())]
    c.add("quotes", "報價與來源一致", "Quotes match the source", not wrong and set(got) <= set(req_p),
          "報價與來源不同：" + "、".join(wrong), "Quotes differ from source: " + ", ".join(wrong))
    missing = [pid for pid in req_p if not source[pid]]
    c.add("missing", "缺報價商品如實列出", "Products without quotes are reported", set(missing) == set(result.get("missing_quotes", [])),
          "缺報價清單不正確。", "The missing-quote list is wrong.")


VERIFIERS = {"plan_chain_restock": _verify_plan, "get_branch_inventory": _verify_inventory,
             "get_chain_summary": _verify_summary, "compare_supplier_quotes": _verify_quotes}


def verify_result(tool, args, result, data):
    """Return {"verdict": pass|fail, "checks": [...]} for one tool result."""
    c = Checks()
    if tool not in VERIFIERS:
        raise ValueError(f"No verifier for tool {tool}")
    c.add("data_version", "資料版本一致", "Same data version",
          result.get("data_sha256") == data.get("data_sha256"),
          "工具結果與規劃時使用的資料版本不同。", "The tool used a different data version than the plan.")
    try:
        VERIFIERS[tool](args, result, data, c)
    except (KeyError, TypeError, ValueError) as exc:
        c.add("structure", "結果格式", "Result structure", False, f"結果缺少必要欄位：{exc}", f"Malformed result: {exc}")
    failed = [i for i in c.items if not i["ok"]]
    return {"verdict": "fail" if failed else "pass", "checks": c.items, "failed": failed,
            "scope": "deterministic recomputation against the pinned snapshot"}
