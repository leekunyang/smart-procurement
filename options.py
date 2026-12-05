"""Budget-safe, deterministic alternative baskets; strategies are not global optima."""
from core import money


def restock_options(catalog, ids, budget, days=None, fill_target=False):
    cap = money(budget)
    products = {p["id"]: p for p in catalog["products"] if p["id"] in ids}
    needs = {pid: max(0, p["target_stock"] - p["stock"])
             for pid, p in products.items() if fill_target or p["stock"] < p["safety_stock"]}
    quotes = {pid: [q for q in catalog["quotes"] if q["product_id"] == pid
                   and (days is None or q["lead_days"] <= days)] for pid in needs}
    options, seen = [], set()
    for strategy, title in (("breadth", "多品項搭配"), ("urgent", "缺貨優先"), ("full", "優先補滿")):
        lines, remaining = {}, cap
        def buy(pid, desired):
            nonlocal remaining
            candidates = []
            for q in quotes[pid]:
                price = money(q["unit_price"])
                maximum = int(remaining // price) if price else max(desired, q["moq"])
                qty = min(max(desired, q["moq"]), maximum)
                if qty >= q["moq"] and qty > 0:
                    candidates.append((q, qty))
            if not candidates:
                return
            q, qty = min(candidates, key=lambda pair: (
                -min(pair[1], desired), money(pair[0]["unit_price"]) * pair[1],
                pair[0]["lead_days"], pair[0]["supplier_id"]))
            cost = money(q["unit_price"]) * qty
            lines[pid] = {**q, "quantity": qty, "subtotal": float(cost)}
            remaining -= cost

        available = [pid for pid, need in needs.items() if need and quotes[pid]]
        if strategy == "breadth":
            # Cheapest entry baskets first, then share remaining funds by target coverage.
            order = sorted(available, key=lambda pid: min(money(q["unit_price"]) * q["moq"] for q in quotes[pid]))
            for pid in order:
                cheapest = min(quotes[pid], key=lambda q: money(q["unit_price"]) * q["moq"])
                buy(pid, min(needs[pid], cheapest["moq"]))
            # Allocate in batches to avoid a loop proportional to stock quantity.
            for pid in sorted(lines, key=lambda pid: lines[pid]["quantity"] / needs[pid]):
                line = lines[pid]
                price = money(line["unit_price"])
                extra = min(max(0, needs[pid] - line["quantity"]),
                            int(remaining // price) if price else needs[pid])
                line["quantity"] += extra
                line["subtotal"] = float(price * line["quantity"])
                remaining -= price * extra
        else:
            order = sorted(available, key=(
                (lambda pid: (products[pid]["stock"] / max(1, products[pid]["safety_stock"]), pid))
                if strategy == "urgent" else
                (lambda pid: min(money(q["unit_price"]) * max(needs[pid], q["moq"]) for q in quotes[pid]))))
            for pid in order:
                buy(pid, needs[pid])
        signature = tuple(sorted((pid, line["supplier_id"], line["quantity"]) for pid, line in lines.items()))
        if not signature or signature in seen:
            continue
        seen.add(signature)
        unmet = [pid for pid, need in needs.items() if lines.get(pid, {}).get("quantity", 0) < need]
        options.append({"title": title, "items": list(lines.values()), "total": float(cap - remaining),
                        "remaining": float(remaining), "unmet": unmet,
                        "unavailable": [pid for pid in needs if needs[pid] and not quotes[pid]]})
    return options


def option_answer(catalog, context, options, selected=None):
    products = {p["id"]: p for p in catalog["products"]}
    suppliers = {s["id"]: s["name"] for s in catalog["suppliers"]}
    rows, summaries = [], []
    for index, option in enumerate(options, 1):
        if selected is not None and index != selected:
            continue
        label = f"方案 {index}：{option['title']}"
        summaries.append(f"**{label}**：{len(option['items'])} 種商品，合計 {option['total']:,.2f} 元，剩餘 {option['remaining']:,.2f} 元；最晚 {max(i['lead_days'] for i in option['items'])} 天到齊。")
        if option["unmet"]:
            summaries.append("尚未補滿目標庫存：" + "、".join(products[p]["name"] for p in option["unmet"]) + "。")
        for item in option["items"]:
            product = products[item["product_id"]]
            rows.append({"方案": label, "商品": product["name"], "供應商": suppliers[item["supplier_id"]],
                         "數量": item["quantity"], "單位": product["unit"], "單價": item["unit_price"],
                         "小計": item["subtotal"], "交貨天數": item["lead_days"],
                         "補貨後庫存": product["stock"] + item["quantity"], "目標庫存": product["target_stock"]})
    deadline = f"最晚 {int(context['days'])} 天到貨" if context.get("days") is not None else "未限制到貨時間"
    heading = f"預算上限 {context['budget']:,.2f} 元；{deadline}。以下每組是獨立方案，金額均含稅與運費。"
    if not options:
        heading += "\n目前預算、交期與最低訂購量下沒有可採購的搭配，或所選商品不需補貨；請調整條件或補齊報價。"
    elif selected is not None:
        heading = f"已選擇方案 {selected}，保留為本次建議，尚未下單。\n\n" + heading
    else:
        heading += f"\n提供 {len(options)} 組不同搭配；可接著說「選第二個」或「改成三天內」。"
    unavailable = sorted({p for option in options for p in option["unavailable"]})
    if unavailable:
        summaries.append("缺少符合交期的報價，未納入採購：" + "、".join(products[p]["name"] for p in unavailable) + "。")
    if options:
        summaries.append("依不同優先順序產生搭配，非保證最佳解；最低訂購量可能使庫存超過目標。尚未下單。")
    return {"intent": "restock", "answer": heading + "\n\n" + "\n\n".join(summaries), "rows": rows,
            "context": {**context, "options": options, "selected_option": selected}, "options": options}
