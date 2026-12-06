"""Read-only chain inventory and deterministic transfer/purchase planning."""
import copy
import hashlib
import json
from decimal import Decimal

from core import ROOT, load_catalog, money


def data_fingerprint(data):
    """SHA256 of the snapshot content; every System 2 step must use the same value."""
    content = {k: v for k, v in data.items() if k != "data_sha256"}
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load_chain():
    data = json.loads((ROOT / "data" / "branches.json").read_text(encoding="utf-8"))
    catalog = load_catalog()
    chain = {**data, "currency": catalog["currency"],
             "products": [{k: p[k] for k in ("id", "name", "unit")} for p in catalog["products"]],
             "suppliers": catalog["suppliers"], "quotes": catalog["quotes"],
             "assumptions": ["教學模擬資料，非即時營運庫存。", "調出店保留目標庫存；同區調貨一天、跨區兩天。",
                             "模擬調貨運費為零，供應商報價含稅運；未計算實際物流費。",
                             "採購 MOQ 逐店逐商品計算，不合併訂單；建議不預留庫存、不下單。"]}
    chain["data_sha256"] = data_fingerprint(chain)
    return chain


def selected_ids(values, known, label):
    if values is None:
        return list(known)
    if not isinstance(values, list) or not values or any(not isinstance(v, str) or v not in known for v in values):
        raise ValueError(f"{label}不存在或選擇為空。")
    return list(dict.fromkeys(values))


def inventory(branch_ids=None, product_ids=None, low_stock_only=False, data=None):
    data = data or load_chain()
    branches = {b["id"]: b for b in data["branches"]}
    products = {p["id"]: p for p in data["products"]}
    bids = selected_ids(branch_ids, branches, "分店")
    pids = selected_ids(product_ids, products, "商品")
    rows = []
    for row in data["inventory"]:
        if row["branch_id"] not in bids or row["product_id"] not in pids:
            continue
        low = row["stock"] < row["safety_stock"]
        if low_stock_only and not low:
            continue
        rows.append({**row, "branch_name": branches[row["branch_id"]]["name"],
                     "product_name": products[row["product_id"]]["name"],
                     "unit": products[row["product_id"]]["unit"], "low_stock": low,
                     "required_quantity": max(0, row["target_stock"] - row["stock"]) if low else 0,
                     "transferable_quantity": max(0, row["stock"] - row["target_stock"])})
    return {"rows": rows, "simulated": True, "data_sha256": data.get("data_sha256")}


def summary(branch_ids=None, data=None):
    data = data or load_chain()
    rows = inventory(branch_ids, data=data)["rows"]
    ids = selected_ids(branch_ids, {b["id"]: b for b in data["branches"]}, "分店")
    result = []
    for bid in ids:
        items = [r for r in rows if r["branch_id"] == bid]
        result.append({"branch_id": bid, "branch_name": next(b["name"] for b in data["branches"] if b["id"] == bid),
                       "sku_count": len(items), "stock_units": sum(r["stock"] for r in items),
                       "low_stock_skus": sum(r["low_stock"] for r in items),
                       "out_of_stock_skus": sum(r["stock"] == 0 for r in items),
                       "required_units": sum(r["required_quantity"] for r in items),
                       "transferable_units": sum(r["transferable_quantity"] for r in items)})
    return {"branches": result, "branch_count": len(result), "simulated": True, "data_sha256": data.get("data_sha256"),
            "notice": "數量合計跨不同商品單位，僅作營運概覽，不代表金額。"}


def plan_restock(branch_ids=None, product_ids=None, budget=None, deadline_days=7,
                 fill_target=False, allow_transfers=True, data=None):
    data = copy.deepcopy(data or load_chain())
    if type(deadline_days) is not int or not 1 <= deadline_days <= 90:
        raise ValueError("到貨期限須為 1–90 的整數天數。")
    if type(fill_target) is not bool or type(allow_transfers) is not bool:
        raise ValueError("補滿與調貨設定須為布林值。")
    cap = money(budget) if budget is not None else None
    if cap is not None and cap > 1000000:
        raise ValueError("預算上限為 1,000,000 元。")
    targets = inventory(branch_ids, product_ids, data=data)["rows"]
    branches = {b["id"]: b for b in data["branches"]}
    stock = {(r["branch_id"], r["product_id"]): r for r in data["inventory"]}
    donor_available = {key: max(0, r["stock"] - r["target_stock"]) for key, r in stock.items()}
    needs = [r for r in targets if r["stock"] < (r["target_stock"] if fill_target else r["safety_stock"])]
    # Out-of-stock first, then stock/safety ratio, with stable IDs as tie breakers.
    needs.sort(key=lambda r: (r["stock"] / max(1, r["safety_stock"]), r["branch_id"], r["product_id"]))
    transfers, purchases, unmet, balances = [], [], [], []
    spent = Decimal(0)
    for target in needs:
        bid, pid = target["branch_id"], target["product_id"]
        required = target["target_stock"] - target["stock"]
        left = required
        if allow_transfers:
            donors = [r for r in stock.values() if r["product_id"] == pid and r["branch_id"] != bid
                      and donor_available[(r["branch_id"], pid)] > 0]
            donors.sort(key=lambda r: (branches[r["branch_id"]]["region"] != branches[bid]["region"], r["branch_id"]))
            for donor in donors:
                days = 1 if branches[donor["branch_id"]]["region"] == branches[bid]["region"] else 2
                if days > deadline_days or left == 0:
                    continue
                qty = min(left, donor_available[(donor["branch_id"], pid)])
                donor_available[(donor["branch_id"], pid)] -= qty
                donor["stock"] -= qty
                stock[(bid, pid)]["stock"] += qty
                left -= qty
                transfers.append({"from_branch": donor["branch_id"], "to_branch": bid,
                                  "product_id": pid, "quantity": qty, "lead_days": days})
        quotes = [q for q in data["quotes"] if q["product_id"] == pid and q["lead_days"] <= deadline_days]
        acquired = 0
        if left:
            candidates = []
            for q in quotes:
                price = money(q["unit_price"])
                qty = max(left, q["moq"])
                if cap is not None and price:
                    qty = min(qty, int((cap - spent) // price))
                if qty >= q["moq"]:
                    candidates.append((q, qty, price * qty))
            if candidates:
                q, qty, cost = min(candidates, key=lambda c: (-min(left, c[1]), c[2], c[0]["supplier_id"]))
                spent += cost
                acquired = qty
                stock[(bid, pid)]["stock"] += qty
                purchases.append({"branch_id": bid, "product_id": pid, "supplier_id": q["supplier_id"],
                                  "quantity": qty, "unit_price": q["unit_price"], "subtotal": float(cost),
                                  "lead_days": q["lead_days"], "moq": q["moq"]})
        remainder = max(0, left - acquired)
        if remainder:
            unmet.append({"branch_id": bid, "product_id": pid, "quantity": remainder,
                          "reason": "預算不足" if quotes else "缺少符合期限的報價或可調庫存"})
        balances.append({"branch_id": bid, "product_id": pid, "stock_before": target["stock"],
                         "transferred_in": required - left, "purchased": acquired,
                         "stock_after": stock[(bid, pid)]["stock"], "target_stock": target["target_stock"]})
    return {"status": "partial" if unmet and (transfers or purchases) else "unavailable" if unmet else "full",
            "branch_ids": list(dict.fromkeys(r["branch_id"] for r in targets)),
            "budget": float(cap) if cap is not None else None, "deadline_days": deadline_days,
            "transfers": transfers, "purchases": purchases, "balances": balances, "unmet_needs": unmet,
            "purchase_total": float(spent), "remaining_budget": float(cap - spent) if cap is not None else None,
            "simulated": True, "executed": False, "data_sha256": data.get("data_sha256"),
            "assumptions": data["assumptions"],
            "strategy": "缺貨優先、同區調貨優先，再依各店完整採購成本選供應商；啟發式規劃，非全域最佳解。"}


def compare_quotes(product_ids=None, deadline_days=None, data=None):
    """Supplier quotes for one or more products; products without quotes are listed, never priced."""
    data = data or load_chain()
    if deadline_days is not None and (type(deadline_days) is not int or not 1 <= deadline_days <= 90):
        raise ValueError("到貨期限須為 1–90 的整數天數。")
    products = {p["id"]: p for p in data["products"]}
    suppliers = {s["id"]: s["name"] for s in data["suppliers"]}
    pids = selected_ids(product_ids, products, "商品")
    rows, missing = [], []
    for pid in pids:
        quotes = [q for q in data["quotes"] if q["product_id"] == pid
                  and (deadline_days is None or q["lead_days"] <= deadline_days)]
        if not quotes:
            missing.append(pid)
            continue
        cheapest = min(quotes, key=lambda q: (money(q["unit_price"]), q["lead_days"], q["supplier_id"]))
        fastest = min(quotes, key=lambda q: (q["lead_days"], money(q["unit_price"]), q["supplier_id"]))
        for q in sorted(quotes, key=lambda q: (money(q["unit_price"]), q["supplier_id"])):
            rows.append({"product_id": pid, "product_name": products[pid]["name"], "supplier_id": q["supplier_id"],
                         "supplier_name": suppliers.get(q["supplier_id"], q["supplier_id"]),
                         "unit_price": q["unit_price"], "lead_days": q["lead_days"], "moq": q["moq"],
                         "min_order_cost": float(money(q["unit_price"]) * q["moq"]),
                         "lowest_unit_price": q is cheapest, "fastest": q is fastest})
    return {"product_ids": pids, "deadline_days": deadline_days, "rows": rows, "missing_quotes": missing,
            "currency": data["currency"], "simulated": True, "data_sha256": data.get("data_sha256"),
            "notice": "單價含稅與運費；比較時也要看最低訂購量與交期。沒有報價的商品不提供價格。"}
