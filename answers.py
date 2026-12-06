"""Deterministic answer text (Traditional Chinese and English) built only from tool results."""
from __future__ import annotations

from review_rules import format_value, id_names

HELP = {"zh": "我可以查詢 10 家分店總覽、跨店庫存、缺貨清單、多商品報價比較，以及跨店調貨與採購規劃。"
              "所有結果都是模擬資料的建議，不會下單、寄信或修改庫存。",
        "en": "I can show the 10-branch overview, stock by branch, low-stock items, quote comparisons for one or more "
              "products, and transfer-and-purchase plans. Everything is a recommendation on simulated data; "
              "nothing is ordered, emailed or changed."}


def _money(value):
    return f"NT${value:,.0f}" if value == int(value) else f"NT${value:,.2f}"


def _scope(req, data, lang):
    return (format_value("branch_ids", req.get("branch_ids"), data, lang) + ("；" if lang == "zh" else "; ")
            + format_value("product_ids", req.get("product_ids"), data, lang))


def compose(tool, result, req, data):
    """{"zh", "en", "rows"} for a verified tool result."""
    if tool == "get_chain_summary":
        rows = result["branches"]
        low, zero = sum(r["low_stock_skus"] for r in rows), sum(r["out_of_stock_skus"] for r in rows)
        return {"zh": f"已查詢 {len(rows)} 家分店：低於安全庫存共 {low} 筆、零庫存 {zero} 筆。",
                "en": f"Checked {len(rows)} branches: {low} item(s) below safety stock, {zero} out of stock.", "rows": rows}
    if tool == "get_branch_inventory":
        rows = result["rows"]
        low = sum(r["low_stock"] for r in rows)
        if req["action"] == "low_stock":
            if not rows:
                return {"zh": f"查詢範圍內沒有低於安全庫存的商品（{_scope(req, data, 'zh')}）。",
                        "en": f"Nothing is below safety stock in this scope ({_scope(req, data, 'en')}).", "rows": rows}
            return {"zh": f"共有 {len(rows)} 筆低於安全庫存（{_scope(req, data, 'zh')}）。",
                    "en": f"{len(rows)} item(s) are below safety stock ({_scope(req, data, 'en')}).", "rows": rows}
        return {"zh": f"查到 {len(rows)} 筆分店商品庫存（{_scope(req, data, 'zh')}），其中 {low} 筆低於安全庫存。",
                "en": f"Found {len(rows)} branch-product stock row(s) ({_scope(req, data, 'en')}); {low} below safety stock.",
                "rows": rows}
    if tool == "compare_supplier_quotes":
        zh, en = [], []
        for pid in result["product_ids"]:
            best = next((r for r in result["rows"] if r["product_id"] == pid and r["lowest_unit_price"]), None)
            if best:
                supplier_zh, _, supplier_en = best["supplier_name"].partition(" / ")
                zh.append(f"{id_names([pid], data)}：最低單價 {supplier_zh} {_money(best['unit_price'])}"
                          f"（{best['lead_days']} 天、最低訂購量 {best['moq']}）")
                en.append(f"{id_names([pid], data, 'en')}: lowest unit price {supplier_en or supplier_zh} "
                          f"{_money(best['unit_price'])} ({best['lead_days']} days, MOQ {best['moq']})")
        missing = result["missing_quotes"]
        text_zh = "以下是供應商報價（含稅與運費）。" + "；".join(zh) + ("。" if zh else "")
        text_en = "Supplier quotes (tax and delivery included). " + "; ".join(en) + ("." if en else "")
        if missing:
            text_zh += f"沒有報價：{id_names(missing, data)}，系統不提供價格。"
            text_en += f" No quote for {id_names(missing, data, 'en')}; no price is given."
        return {"zh": text_zh + "比較時也要看最低訂購量與交期。",
                "en": text_en + " Compare MOQ and lead time as well as unit price.", "rows": result["rows"]}
    if tool == "plan_chain_restock":
        t, p, u = len(result["transfers"]), len(result["purchases"]), len(result["unmet_needs"])
        cond_zh = (f"條件：預算 {format_value('budget', req.get('budget'), data)}、{req['deadline_days']} 天內到貨、"
                   f"{'補滿目標庫存' if req['fill_target'] else '補到目標（只處理低於安全庫存的項目）'}、"
                   f"{'允許跨店調貨' if req['allow_transfers'] else '不調貨、只採購'}。")
        cond_en = (f"Conditions: budget {format_value('budget', req.get('budget'), data, 'en')}, delivery within "
                   f"{req['deadline_days']} day(s), {'top up every item to target' if req['fill_target'] else 'restock items below safety stock'}, "
                   f"{'transfers allowed' if req['allow_transfers'] else 'purchase only, no transfers'}.")
        zh = f"建議調貨 {t} 筆、採購 {p} 筆，預估採購總額 {_money(result['purchase_total'])}"
        en = f"Suggested {t} transfer(s) and {p} purchase line(s); estimated purchase total {_money(result['purchase_total'])}"
        if u:
            zh += f"；仍有 {u} 筆未補足。"
            en += f"; {u} need(s) remain unmet."
        else:
            zh += "；所有需補項目都已涵蓋。" if result["balances"] else "；範圍內沒有需要補貨的項目。"
            en += "; every need is covered." if result["balances"] else "; nothing in this scope needs restocking."
        return {"zh": zh + cond_zh + "這是規劃建議，尚未執行調貨或下單。",
                "en": en + " " + cond_en + " This is a recommendation; nothing has been transferred or ordered.", "rows": []}
    raise ValueError(f"Unknown tool {tool}")
