"""Chain operations workspace backed by read-only MCP tools."""
import json

import streamlit as st

from chain import inventory, summary
from chain_assistant import run_chain_chat
from core import money
from mcp_client import call_tool


@st.cache_data(ttl=30)
def chain_snapshot():
    return call_tool("get_chain_catalog")[0]


def show_table(rows):
    data = chain_snapshot()
    names = {b["id"]: b["name"] for b in data["branches"]}
    names.update({p["id"]: p["name"] for p in data["products"]})
    names.update({s["id"]: s["name"] for s in data["suppliers"]})
    labels = {"branch_id": "分店", "branch_name": "分店名稱", "product_id": "商品", "product_name": "商品名稱",
              "sku_count": "商品種類", "stock_units": "庫存數量合計", "low_stock_skus": "待補商品數",
              "out_of_stock_skus": "零庫存商品數", "required_units": "需補數量合計", "transferable_units": "可調餘量合計",
              "stock": "現有庫存", "safety_stock": "安全庫存", "target_stock": "目標庫存", "unit": "單位",
              "low_stock": "需補貨", "required_quantity": "需補數量", "transferable_quantity": "可調餘量",
              "from_branch": "調出分店", "to_branch": "調入分店", "quantity": "數量", "lead_days": "預計到貨天數",
              "supplier_id": "供應商", "unit_price": "單價（元）", "subtotal": "小計（元）", "moq": "最低訂購量",
              "stock_before": "原庫存", "transferred_in": "調入數量", "purchased": "採購數量",
              "stock_after": "補貨後庫存", "reason": "原因"}
    id_fields = {"branch_id", "product_id", "supplier_id", "from_branch", "to_branch"}
    st.dataframe([{labels.get(k, k): f"{v} · {names.get(v, v)}" if k in id_fields else v for k, v in row.items()}
                  for row in rows], hide_index=True, width="stretch")


def show_plan(result):
    cols = st.columns(4)
    cols[0].metric("預估採購金額", f"NT${result['purchase_total']:,.2f}")
    cols[1].metric("調貨筆數", len(result["transfers"]))
    cols[2].metric("採購筆數", len(result["purchases"]))
    cols[3].metric("未補足筆數", len(result["unmet_needs"]))
    for title, field in [("跨店調貨建議", "transfers"), ("供應商採購建議", "purchases"),
                         ("需求店補貨後預估庫存", "balances"), ("尚未補足", "unmet_needs")]:
        st.markdown(f"**{title}**")
        if result[field]:
            show_table(result[field])
        else:
            st.caption("無")
    st.caption(result["strategy"])
    for assumption in result["assumptions"]:
        st.caption(assumption)


def render_chain(mode, model, api_key):
    st.subheader("連鎖文具店營運助理")
    st.caption("10 家分店 · 120 筆分店商品庫存 · 模擬資料 · 所有調貨與採購均為建議")
    try:
        data = chain_snapshot()
    except OSError as exc:
        st.error(str(exc))
        return
    branches = {b["id"]: b["name"] for b in data["branches"]}
    products = {p["id"]: p["name"] for p in data["products"]}
    stats = summary(data=data)
    cols = st.columns(4)
    cols[0].metric("分店數", len(branches))
    cols[1].metric("每店商品數", len(products))
    cols[2].metric("低於安全庫存筆數", sum(r["low_stock_skus"] for r in stats["branches"]))
    cols[3].metric("零庫存筆數", sum(r["out_of_stock_skus"] for r in stats["branches"]))
    show_table(stats["branches"])
    st.caption(stats["notice"])

    scope = st.selectbox("營運範圍", ["all", *branches],
                         format_func=lambda b: "全部 10 家分店" if b == "all" else f"{b} · {branches[b]}", key="chain_scope")
    bids = None if scope == "all" else [scope]
    # Histories are isolated per selected branch scope.
    histories = st.session_state.setdefault("chain_histories", {})
    history = histories.setdefault(scope, [])
    st.markdown("**詢問連鎖助理**")
    st.caption("例如：比較 B001 和 B006 的 A4 庫存／哪些分店缺貨？／預算五千元、三天內，幫 B001 補滿 A4 紙")
    for record in history:
        with st.chat_message("user"):
            st.write(record["request"]["text"])
        with st.chat_message("assistant"):
            st.write(record["chat_answer"]["answer"].replace("$", r"\$"))
            if record["chat_answer"]["rows"]:
                show_table(record["chat_answer"]["rows"])
            if record.get("resolved_tool") == "plan_chain_restock" and record.get("tool_result"):
                show_plan(record["tool_result"])
            st.caption("語意辨識：真實模型；數字與方案：MCP 工具計算。" if record["source"] == "live_llm"
                       else "API 呼叫失敗。" if record["source"] == "api_error" else "離線關鍵字辨識與 MCP 工具計算。")
    with st.form("chain_chat_form", clear_on_submit=True):
        question = st.text_area("輸入連鎖營運問題", key="chain_question", max_chars=4000)
        asked = st.form_submit_button("詢問連鎖助理", type="primary")
    if asked:
        if mode == "live_llm" and (not api_key or not model):
            st.error("服務尚未完成設定，請聯絡管理員。")
        else:
            try:
                with st.spinner("助理正在查詢分店與計算建議…"):
                    turns = [{"user": r["request"]["text"], "tool": r.get("resolved_tool"),
                              "arguments": r.get("resolved_arguments"), "answer": r["chat_answer"]["answer"]}
                             for r in history]
                    history.append(run_chain_chat(question, mode, model, api_key, bids, turns))
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    if history:
        st.download_button("下載連鎖對話與工具紀錄", json.dumps(history, ensure_ascii=False, indent=2),
                           file_name=f"chain-chat-{scope}.json", mime="application/json")
        if st.button("清除目前分店對話", key="clear_chain_chat"):
            histories[scope] = []
            st.rerun()

    with st.expander("分店庫存明細與篩選"):
        filter_products = st.multiselect("查詢商品（空白為全部）", list(products), format_func=lambda p: f"{p} · {products[p]}", key="chain_filter_products")
        low = st.checkbox("只看低於安全庫存", key="chain_low_only")
        rows = inventory(bids, filter_products or None, low, data)["rows"]
        show_table(rows)
        st.download_button("下載篩選庫存 JSON", json.dumps(rows, ensure_ascii=False, indent=2),
                           file_name="branch-inventory.json", mime="application/json")

    st.markdown("**調貨與採購規劃**")
    st.caption("需求範圍使用上方分店選擇；其他分店可提供超過目標庫存的餘量。留白預算代表無上限。")
    with st.form("chain_plan_form"):
        selected_products = st.multiselect("規劃商品（空白為全部）", list(products),
                                           format_func=lambda p: f"{p} · {products[p]}", key="chain_plan_products")
        budget_text = st.text_input("全案採購預算（元）", placeholder="例如 5000，或留白", key="chain_budget")
        days = st.selectbox("到貨期限（天）", [1, 2, 3, 7, 14, 30], index=3, key="chain_days")
        fill = st.checkbox("將所選商品補至目標庫存（含未低於安全庫存的商品）", key="chain_fill")
        transfers = st.checkbox("優先使用跨店餘量調貨", value=True, key="chain_transfers")
        generate = st.form_submit_button("產生連鎖補貨建議")
    if generate:
        try:
            budget = float(money(budget_text.strip().replace(",", ""))) if budget_text.strip() else None
            args = {"branch_ids": bids, "product_ids": selected_products or None, "budget": budget,
                    "deadline_days": days, "fill_target": fill, "allow_transfers": transfers}
            with st.spinner("正在計算調貨與採購…"):
                result, trace = call_tool("plan_chain_restock", args)
            st.session_state["chain_plan"] = {"request": args, "result": result, "mcp_trace": trace}
        except (ValueError, OSError) as exc:
            st.error(str(exc))
    plan = st.session_state.get("chain_plan")
    if plan:
        st.info("下方結果保留產生當下的條件；更改範圍或表單後，請重新產生建議。")
        st.caption(f"需求分店：{', '.join(plan['result']['branch_ids'])} · 期限 {plan['request']['deadline_days']} 天 · "
                   + (f"預算 NT${plan['request']['budget']:,.2f}" if plan['request']['budget'] is not None else "無預算上限"))
        show_plan(plan["result"])
        st.download_button("下載調貨與採購建議 JSON", json.dumps(plan, ensure_ascii=False, indent=2),
                           file_name="chain-restock-plan.json", mime="application/json")
