"""Chain operations workspace: System 2 multi-agent assistant backed by read-only MCP tools."""
import csv
import html
import io
import json
from datetime import datetime
from uuid import uuid4

import streamlit as st

from chain import inventory, summary
from chain_assistant import run_chain_chat
from core import money
from mcp_client import MCPSession, call_tool
from pipeline import STAGES, run_system2
from review_rules import FIELD_LABELS, format_value
from storage import save_run

OK_STATUSES = ("passed", "corrected", "confirmed")
TEXT = {
    "zh": {
        "title": "連鎖文具店營運助理", "caption": "10 家分店 · 120 筆分店商品庫存 · 模擬資料 · 所有調貨與採購均為建議",
        "branches": "分店數", "products": "每店商品數", "low": "低於安全庫存筆數", "zero": "零庫存筆數",
        "notice": "數量合計跨不同商品單位，僅作營運概覽，不代表金額。", "scope": "營運範圍", "all": "全部 10 家分店",
        "flow": "處理流程", "s2": "System 2：多代理審核（預設）", "s1": "System 1：單次路由（對照用）",
        "ask": "詢問連鎖助理", "ask_hint": "例如：比較台北所有分店與台中所有分店的 A4 紙庫存／預算五千元、三天內，幫 B001 補滿 A4 紙／改一百元",
        "input": "輸入連鎖營運問題", "send": "詢問連鎖助理", "state": "目前需求（追問只會修改你提到的欄位）",
        "no_state": "尚無需求。送出第一個問題後，系統會在這裡保存結構化條件。", "new_req": "開始新需求",
        "new_req_hint": "保留畫面上的舊對話，但不會再把它們提供給模型作為上下文。",
        "new_chat": "開始新對話", "history": "營運助理歷史紀錄", "delete_chat": "刪除",
        "download": "下載對話與完整審核紀錄 JSON", "working": "System 2 處理中…",
        "done": "完成", "understood": "系統理解的需求", "draft_only": "規劃 Agent 的理解（未執行）",
        "changed": "本輪變更", "field": "欄位", "value": "內容", "process": "Agent 協作過程（每一步都保留原始輸出）",
        "before_after": "審核前後對照", "initial": "規劃 Agent 初稿", "final": "修正後（已執行）",
        "options": "請選擇：", "s1_caption": "System 1 對照：單次模型路由，沒有審核或修正。",
        "filter": "分店庫存明細與篩選", "filter_products": "查詢商品（空白為全部）", "low_only": "只看低於安全庫存",
        "download_inv": "下載篩選庫存 JSON", "form": "獨立調貨與採購規劃",
        "form_caption": "此表單直接由 MCP 計算，不會影響上方「詢問連鎖助理」的對話或回答。需求範圍使用上方分店選擇；其他分店可提供超過目標庫存的餘量。留白預算代表無上限。",
        "plan_products": "規劃商品（空白為全部）", "budget": "全案採購預算（元）", "budget_ph": "例如 5000，或留白",
        "days": "到貨期限（天）", "fill": "將所選商品補至目標庫存（含未低於安全庫存的商品）",
        "transfers": "優先使用跨店餘量調貨", "compare": "並排比較「允許調貨」與「僅採購」",
        "generate": "產生連鎖補貨建議", "plan_info": "下方結果保留產生當下的條件；更改範圍或表單後，請重新產生建議。",
        "download_plan": "下載建議 JSON", "download_csv": "下載調貨與採購明細 CSV",
        "plan_verification_failed": "驗證未通過的方案不會作為建議或提供下載，僅保留於診斷區。",
        "unverified_candidate": "驗證失敗候選方案（僅供診斷，不可作為建議）",
        "verified_download_note": "下載內容僅包含驗證通過的方案。",
        "with_transfers": "允許調貨", "purchase_only": "僅採購（不調貨）",
        "verified": "結果驗證", "checks_passed": "項檢查通過", "metric_total": "預估採購金額",
        "metric_transfers": "調貨筆數", "metric_purchases": "採購筆數", "metric_unmet": "未補足筆數",
        "sections": [("跨店調貨建議", "transfers"), ("供應商採購建議", "purchases"),
                     ("需求店補貨後預估庫存", "balances"), ("尚未補足", "unmet_needs")], "none": "無",
        "source_live": "語意：真實模型（規劃 + 審核兩個 Agent）；數字與方案：MCP 工具計算並經獨立驗證。",
        "source_offline": "離線示範：規則代替模型，非 AI 實測；數字與方案由 MCP 工具計算並驗證。",
        "source_replay": "重播紀錄中的 System 1 輸出。", "source_choice": "依你的選擇執行，結果經獨立驗證。",
        "saved": "已保存為紀錄", "agent_overruled": "已由規則否決", "rules": "規則審核", "agent": "審核 Agent",
        "source_manual": "人工輸入的草稿經規則與審核 Agent 審核；修正（若有）由規劃 Agent 完成；數字由 MCP 工具計算並驗證。",
        "source_s1live": "草稿：System 1 本次即時輸出；審核：規則 + 審核 Agent；數字與方案：MCP 工具計算並經獨立驗證。",
        "see_review": "想看每個 Agent 的審核與修正細節、審核任一份草稿，或重播 System 1 的歷史錯誤，請到「多代理審核」分頁。",
    },
    "en": {
        "title": "Chain stationery operations assistant", "caption": "10 branches · 120 branch-product stock rows · simulated data · every transfer and purchase is a recommendation",
        "branches": "Branches", "products": "Products per branch", "low": "Rows below safety stock", "zero": "Out-of-stock rows",
        "notice": "Unit totals mix product units; overview only, not money.", "scope": "Branch scope", "all": "All 10 branches",
        "flow": "Pipeline", "s2": "System 2: multi-agent review (default)", "s1": "System 1: single routing call (baseline)",
        "ask": "Ask the chain assistant", "ask_hint": "e.g. Compare A4 paper stock in all Taipei and Taichung branches / Budget NT$5,000, within 3 days, top up A4 paper at B001 / change the budget to 100",
        "input": "Your question", "send": "Ask", "state": "Current requirement (a follow-up only changes the fields you mention)",
        "no_state": "No requirement yet. After your first question the structured conditions are kept here.", "new_req": "Start a new requirement",
        "new_req_hint": "Keeps earlier messages visible but excludes them from the model context.",
        "new_chat": "New chat", "history": "Operations assistant history", "delete_chat": "Delete",
        "download": "Download conversation and full review log (JSON)", "working": "System 2 is working…",
        "done": "Done", "understood": "Requirement understood by the system", "draft_only": "Planner's reading (not executed)",
        "changed": "Changed this turn", "field": "Field", "value": "Value", "process": "Agent collaboration (every raw output is kept)",
        "before_after": "Before and after review", "initial": "Planner's first draft", "final": "After correction (executed)",
        "options": "Please choose:", "s1_caption": "System 1 baseline: one routing call, no review or correction.",
        "filter": "Branch stock detail and filters", "filter_products": "Products (empty = all)", "low_only": "Below safety stock only",
        "download_inv": "Download filtered stock (JSON)", "form": "Independent transfer and purchase planning",
        "form_caption": "This form calculates directly with MCP and does not affect the conversation or answers in “Ask the chain assistant.” Uses the branch scope above; other branches can give stock above their target. Empty budget = no cap.",
        "plan_products": "Products to plan (empty = all)", "budget": "Shared purchase budget (TWD)", "budget_ph": "e.g. 5000, or empty",
        "days": "Delivery deadline (days)", "fill": "Top up the selected products to target stock",
        "transfers": "Use surplus from other branches first", "compare": "Compare “transfers allowed” with “purchase only” side by side",
        "generate": "Generate chain restock plan", "plan_info": "Results keep the conditions used; regenerate after changing the scope or form.",
        "download_plan": "Download plan (JSON)", "download_csv": "Download transfer and purchase lines (CSV)",
        "plan_verification_failed": "Plans that fail verification are not recommendations or downloadable; they are kept only for diagnostics.",
        "unverified_candidate": "Unverified candidate (diagnostic only; not a recommendation)",
        "verified_download_note": "Downloads include only verified plans.",
        "with_transfers": "Transfers allowed", "purchase_only": "Purchase only (no transfers)",
        "verified": "Result check", "checks_passed": "checks passed", "metric_total": "Estimated purchase total",
        "metric_transfers": "Transfers", "metric_purchases": "Purchase lines", "metric_unmet": "Unmet needs",
        "sections": [("Transfers between branches", "transfers"), ("Supplier purchases", "purchases"),
                     ("Stock after restocking", "balances"), ("Unmet needs", "unmet_needs")], "none": "None",
        "source_live": "Meaning: live model (planning + review agents); numbers and plans: MCP tools, independently verified.",
        "source_offline": "Offline demo: rules stand in for the model, not AI evidence; numbers come from MCP tools and are verified.",
        "source_replay": "Replay of a recorded System 1 output.", "source_choice": "Run with your choice; the result was independently verified.",
        "saved": "Saved as record", "agent_overruled": "overruled by rules", "rules": "Rule review", "agent": "Review agent",
        "source_manual": "A hand-written draft reviewed by the rules and the review agent; any correction is by the planning agent; numbers come from MCP tools and are verified.",
        "source_s1live": "Draft: live System 1 output from this run; review: rules + review agent; numbers and plans: MCP tools, independently verified.",
        "see_review": "To see each agent's review and correction in detail, review any draft, or replay recorded System 1 errors, open the “Multi-agent review” tab.",
    },
}
STATUS = {
    "passed": ("✅ 審核通過", "✅ Review passed"),
    "corrected": ("🔁 審核退回 {n} 次，修正後通過", "🔁 Sent back {n} time(s), passed after correction"),
    "clarify": ("❓ 需要你確認", "❓ Needs your confirmation"),
    "confirm": ("❓ 審核仍有疑慮，請確認後再執行", "❓ Review still has doubts; confirm before running"),
    "blocked": ("⛔ 已攔截，未執行", "⛔ Blocked, nothing was run"),
    "help": ("ℹ️ 服務範圍說明", "ℹ️ What I can do"),
    "error": ("⚠️ 無法完成", "⚠️ Could not complete"),
    "confirmed": ("👤 依你的選擇執行，結果驗證通過", "👤 Run with your choice; result verified"),
}
LABELS = {
    "branch_id": ("分店", "Branch"), "branch_name": ("分店名稱", "Branch name"), "product_id": ("商品", "Product"),
    "product_name": ("商品名稱", "Product name"), "sku_count": ("商品種類", "SKUs"), "stock_units": ("庫存數量合計", "Units in stock"),
    "low_stock_skus": ("待補商品數", "Below safety"), "out_of_stock_skus": ("零庫存商品數", "Out of stock"),
    "required_units": ("需補數量合計", "Units needed"), "transferable_units": ("可調餘量合計", "Transferable surplus"),
    "stock": ("現有庫存", "Stock"), "safety_stock": ("安全庫存", "Safety stock"), "target_stock": ("目標庫存", "Target stock"),
    "unit": ("單位", "Unit"), "low_stock": ("需補貨", "Below safety"), "required_quantity": ("需補數量", "Needed"),
    "transferable_quantity": ("可調餘量", "Surplus"), "from_branch": ("調出分店", "From"), "to_branch": ("調入分店", "To"),
    "quantity": ("數量", "Quantity"), "lead_days": ("預計到貨天數", "Lead days"), "supplier_id": ("供應商", "Supplier"),
    "supplier_name": ("供應商名稱", "Supplier name"), "unit_price": ("單價（元）", "Unit price (TWD)"),
    "subtotal": ("小計（元）", "Subtotal (TWD)"), "moq": ("最低訂購量", "MOQ"), "stock_before": ("原庫存", "Before"),
    "transferred_in": ("調入數量", "Transferred in"), "purchased": ("採購數量", "Purchased"),
    "stock_after": ("補貨後庫存", "After"), "reason": ("原因", "Reason"), "min_order_cost": ("最低訂購金額", "Minimum order cost"),
    "lowest_unit_price": ("最低單價", "Lowest price"), "fastest": ("最快到貨", "Fastest"),
}


DRAFT_TITLES = {"recorded": ("System 1 歷史草稿（重播紀錄，非本次生成）", "System 1 draft (recorded, replayed)"),
                "system1_live": ("System 1 草稿（本次即時生成）", "System 1 draft (generated in this run)"),
                "manual": ("人工輸入的草稿（非模型輸出）", "Hand-written draft (not model output)")}


def T(lang, key):
    return TEXT[lang][key]


@st.cache_data(ttl=30)
def chain_snapshot():
    return call_tool("get_chain_catalog")[0]


def name_map(data, lang):
    names = {b["id"]: b["name"] if lang == "zh" else b.get("name_en", b["name"]) for b in data["branches"]}
    for p in data["products"]:
        zh, _, en = p["name"].partition(" / ")
        names[p["id"]] = zh if lang == "zh" else (en or zh)
    for s in data["suppliers"]:
        zh, _, en = s["name"].partition(" / ")
        names[s["id"]] = zh if lang == "zh" else (en or zh)
    return names


def show_table(rows, lang="zh", data=None):
    data = data or chain_snapshot()
    names = name_map(data, lang)
    i = 0 if lang == "zh" else 1
    id_fields = {"branch_id", "product_id", "supplier_id", "from_branch", "to_branch"}
    skip = {"branch_name", "product_name", "supplier_name"}
    st.dataframe([{LABELS.get(k, (k, k))[i]: f"{v} · {names.get(v, v)}" if k in id_fields else v
                   for k, v in row.items() if k not in skip} for row in rows], hide_index=True, width="stretch")


def show_plan(result, lang="zh", data=None):
    total = html.escape(f"NT${result['purchase_total']:,.2f}")
    st.markdown(f"**{html.escape(T(lang, 'metric_total'))}**")
    st.markdown(
        f'<div title="{total}" style="box-sizing:border-box;width:100%;white-space:nowrap;'
        f'overflow-x:auto;overflow-y:hidden;font-size:clamp(1.125rem,2.5vw,2rem);'
        f'line-height:1.4;font-weight:600;font-variant-numeric:tabular-nums">{total}</div>',
        unsafe_allow_html=True,
    )
    cols = st.columns(3)
    cols[0].metric(T(lang, "metric_transfers"), len(result["transfers"]))
    cols[1].metric(T(lang, "metric_purchases"), len(result["purchases"]))
    cols[2].metric(T(lang, "metric_unmet"), len(result["unmet_needs"]))
    for title, field in T(lang, "sections"):
        st.markdown(f"**{title}**")
        if result[field]:
            show_table(result[field], lang, data)
        else:
            st.caption(T(lang, "none"))
    if lang == "zh":
        st.caption(result["strategy"])
        for assumption in result["assumptions"]:
            st.caption(assumption)
    else:
        st.caption("Heuristic: out-of-stock first, same-region transfers first, then the cheapest full purchase per "
                   "branch; not a global optimum. Simulated transfers cost nothing; MOQ applies per branch and product.")


def requirement_rows(req, data, lang, changed=()):
    i = 0 if lang == "zh" else 1
    keys = ("action", "branch_ids", "product_ids")
    if req["action"] == "restock":
        keys += ("budget", "deadline_days", "fill_target", "allow_transfers")
    elif req["action"] == "quotes":
        keys = ("action", "product_ids", "deadline_days")
    elif req["action"] == "summary":
        keys = ("action", "branch_ids")
    return [{T(lang, "field"): FIELD_LABELS[k][i] if lang == "zh" else FIELD_LABELS[k][i].capitalize(),
             T(lang, "value"): format_value(k, req[k], data, lang),
             T(lang, "changed"): "✱" if k in changed else ""} for k in keys]


def checks_summary(verification, lang):
    passed = sum(c["ok"] for c in verification["checks"])
    return f"{T(lang, 'verified')}：{passed}/{len(verification['checks'])} {T(lang, 'checks_passed')}" if lang == "zh" \
        else f"{T(lang, 'verified')}: {passed}/{len(verification['checks'])} {T(lang, 'checks_passed')}"


def render_steps(record, data, lang):
    zh = lang == "zh"
    for n, step in enumerate(record["steps"], 1):
        agent, stage = step.get("agent"), step["stage"]
        if agent == "planner":
            title = ("需求規劃 Agent" if zh else "Planning agent") + (" · 修正稿" if zh and stage == "revise" else " · revision" if stage == "revise" else "")
            if step.get("replayed"):
                kind = step.get("draft_kind", "recorded")
                title = DRAFT_TITLES[kind][0 if zh else 1]
            st.markdown(f"**{n}. {title}** · `{step.get('model')}` · {step.get('status')}"
                        + (f" · {step['latency_seconds']:.1f}s" if step.get("latency_seconds") else ""))
            parsed = step.get("parsed")
            if parsed and parsed.get("requirement"):
                st.dataframe(requirement_rows(parsed["requirement"], data, lang), hide_index=True, width="stretch")
            if parsed and parsed.get("evidence"):
                st.caption(("原文依據：" if zh else "Evidence: ") + "；".join(f"{k} ← 「{v}」" for k, v in parsed["evidence"].items()))
            if step.get("parse_error"):
                st.warning(("輸出格式錯誤：" if zh else "Format error: ") + step["parse_error"])
            if step.get("raw_output"):
                st.code(step["raw_output"], language="json")
        elif agent == "rules" and stage == "review":
            verdict = {"pass": ("通過", "pass"), "revise": ("退回修正", "send back"), "clarify": ("請使用者確認", "ask the user")}[step["verdict"]]
            st.markdown(f"**{n}. {T(lang, 'rules')}** · MCP `check_request_scope` · {verdict[0 if zh else 1]}")
            for issue in step["issues"]:
                st.write(("🔴 " if issue["severity"] == "revise" else "🟡 ") + f"`{issue['code']}` " + issue["message_zh" if zh else "message_en"])
            grounded = [c for c in step["checks"] if c["status"] in ("ok", "issue")]
            if grounded:
                basis = {"explicit": ("原文", "words"), "inherited": ("上一輪", "previous"), "ui_scope": ("上方選擇", "selection"), "default": ("預設", "default")}
                st.caption(("逐欄核對：" if zh else "Field checks: ") + "、".join(
                    f"{FIELD_LABELS[c['field']][0 if zh else 1]}（{basis[c['basis']][0 if zh else 1]}）{'✓' if c['status'] == 'ok' else '✗'}"
                    for c in grounded))
        elif agent == "reviewer":
            verdict = step.get("verdict") or step.get("status")
            st.markdown(f"**{n}. {T(lang, 'agent')}** · `{step.get('model')}` · {verdict}"
                        + (f" · {step['latency_seconds']:.1f}s" if step.get("latency_seconds") else ""))
            for issue in step.get("active_issues", []):
                st.write("🔴 " + issue["message_zh"])
            for issue in step.get("overruled_issues", []):
                st.write(f"⚪ ~~{issue['message_zh']}~~ （{T(lang, 'agent_overruled')}：{issue['overruled_because']}）")
            if step.get("parse_error"):
                st.caption(("審核 Agent 輸出無法解析，只採用規則審核：" if zh else "Reviewer output unreadable; rules only: ") + step["parse_error"])
            if step.get("raw_output"):
                st.code(step["raw_output"], language="json")
        elif stage == "execute":
            st.markdown(f"**{n}. MCP** `{step['tool']}` · {step.get('latency_seconds', 0):.3f}s")
            st.code(json.dumps(step["arguments"], ensure_ascii=False), language="json")
        elif stage == "verify":
            st.markdown(f"**{n}. {checks_summary({'checks': step['checks']}, lang)}** · MCP `verify_chain_result`")
            st.caption("、".join(("✓ " if c["ok"] else "✗ ") + c["label_zh" if zh else "label_en"] for c in step["checks"]))
        elif stage == "user_choice":
            st.markdown(f"**{n}. " + ("使用者選擇" if zh else "User choice") + f"** · {step.get('option_id')}")


def render_s2(record, lang="zh", key=None, on_choice=None, expanded=False):
    """Render one System 2 record. on_choice(option) makes clarification options clickable."""
    data = record.get("catalog") or chain_snapshot()
    zh = lang == "zh"
    status = record["status"]
    label = STATUS.get(status, (status, status))[0 if zh else 1].format(n=record.get("revisions", 0))
    if status in ("blocked", "error"):
        st.error(label)
    elif status in ("clarify", "confirm"):
        st.warning(label)
    elif status == "help":
        st.info(label)
    else:
        st.success(label + (f" · {checks_summary(record['verification'], lang)}" if record.get("verification") else ""))
    final, initial = record.get("requirement_final"), record.get("requirement_initial")
    if final:
        st.markdown(f"**{T(lang, 'understood')}**")
        st.dataframe(requirement_rows(final, data, lang, record.get("changed_fields", [])), hide_index=True, width="stretch")
    elif initial and status in ("clarify", "confirm", "blocked"):
        st.markdown(f"**{T(lang, 'draft_only')}**")
        st.dataframe(requirement_rows(initial, data, lang), hide_index=True, width="stretch")
    if status == "corrected" and initial and final:
        st.markdown(f"**{T(lang, 'before_after')}**")
        fixes = [i for s in record["steps"] if s["stage"] == "review" and s.get("attempt") == 0
                 for i in (s.get("issues", []) + s.get("active_issues", []))]
        for issue in fixes:
            st.write("🔍 " + issue["message_zh" if zh else "message_en"])
        left, right = st.columns(2)
        left.caption(T(lang, "initial"))
        left.dataframe(requirement_rows(initial, data, lang), hide_index=True, width="stretch")
        right.caption(T(lang, "final"))
        right.dataframe(requirement_rows(final, data, lang, [f for f in final if initial.get(f) != final.get(f)]),
                        hide_index=True, width="stretch")
    if record.get("answer"):
        st.write(record["answer"]["zh" if zh else "en"].replace("$", r"\$"))
        if record.get("tool") == "plan_chain_restock" and record.get("tool_result"):
            show_plan(record["tool_result"], lang, data)
        elif record["answer"].get("rows"):
            show_table(record["answer"]["rows"], lang, data)
    if record.get("clarification"):
        message = record["clarification"]["message_zh" if zh else "message_en"]
        st.markdown(message.replace("$", r"\$").replace("\n", "  \n"))
        options = record["clarification"].get("options", [])
        if options and on_choice:
            st.caption(T(lang, "options"))
            for option in options:
                st.button(option["label_zh" if zh else "label_en"], key=f"{key}_{option['id']}",
                          on_click=on_choice, args=(record, option))
    if record.get("error"):
        st.write(record["error"]["message_zh" if zh else "message_en"])
    with st.expander(T(lang, "process") + f" · {len(record['steps'])}", expanded=expanded):
        render_steps(record, data, lang)
        st.caption(f"{record['flow_version']} · data {str(record.get('data_sha256', ''))[:12]} · "
                   f"{record['latency_seconds']:.1f}s · run {record['id'][:8]}")
    source = record.get("source")
    if (record["request"].get("replay") or {}).get("kind") == "system1_live" and source == "live_llm":
        source = "system1_live"
    st.caption(T(lang, {"live_llm": "source_live", "offline_demo": "source_offline", "replay": "source_replay",
                        "user_confirmed": "source_choice", "manual_draft": "source_manual",
                        "system1_live": "source_s1live"}.get(source, "source_live")) if source != "api_error" else "")


def render_s1(record, lang):
    st.write(record["chat_answer"]["answer"].replace("$", r"\$"))
    if record["chat_answer"]["rows"]:
        show_table(record["chat_answer"]["rows"], lang)
    if record.get("resolved_tool") == "plan_chain_restock" and record.get("tool_result"):
        show_plan(record["tool_result"], lang)
    st.caption(T(lang, "s1_caption") + f" tool={record.get('resolved_tool')} args={json.dumps(record.get('resolved_arguments'), ensure_ascii=False)}")


def _choose(record, option):
    thread_id = st.session_state["chain_active_thread"]
    thread = next((item for item in st.session_state.get("chain_threads", []) if item["id"] == thread_id), None)
    if thread:
        scope = option["requirement"].get("branch_ids")
        thread["effective_scope"] = scope
        thread["effective_scope_active"] = True
        thread["title"] = _thread_title(scope, datetime.fromisoformat(thread["created_at"]))
        if scope is None:
            thread["scope"] = "all"
            st.session_state["chain_scope"] = "all"
        elif len(scope) == 1:
            thread["scope"] = scope[0]
            st.session_state["chain_scope"] = scope[0]
    st.session_state["chain_pending_choice"] = {"text": record["request"]["text"], "option": option,
                                                "ui_scope": record["request"].get("ui_branch_scope"),
                                                "previous": record["request"].get("previous_requirement"),
                                                "thread_id": thread_id}


def _thread_title(scope, created):
    english = st.session_state.get("chain_lang") == "English"
    if scope is None:
        scope_label = "All 10 branches" if english else "全部 10 家分店"
    elif isinstance(scope, list):
        scope_label = "+".join(scope)
    else:
        scope_label = scope
    return f"{scope_label} {created.year}/{created.month}/{created.day} {created.hour:02}:{created.minute:02}"


def _new_chain_thread(scope, flow):
    created = datetime.now().astimezone()
    thread = {"id": uuid4().hex, "scope": scope, "flow": flow, "created_at": created.isoformat(timespec="minutes"),
              "title": _thread_title(None if scope == "all" else [scope], created),
              "history": [], "state": None, "context_start": 0,
              "effective_scope": None, "effective_scope_active": False}
    st.session_state.setdefault("chain_threads", []).append(thread)
    st.session_state["chain_active_thread"] = thread["id"]
    return thread


def _activate_chain_thread(thread_id):
    thread = next((item for item in st.session_state.get("chain_threads", []) if item["id"] == thread_id), None)
    if thread:
        st.session_state["chain_active_thread"] = thread_id
        st.session_state["chain_scope"] = thread["scope"]
        st.session_state["chain_flow"] = thread["flow"]


def _delete_chain_thread(thread_id):
    threads = st.session_state.get("chain_threads", [])
    st.session_state["chain_threads"] = [item for item in threads if item["id"] != thread_id]
    if st.session_state.get("chain_active_thread") == thread_id:
        remaining = st.session_state["chain_threads"]
        if remaining:
            _activate_chain_thread(remaining[-1]["id"])
        else:
            _new_chain_thread(st.session_state.get("chain_scope", "all"),
                              st.session_state.get("chain_flow", "system2"))


def _start_chain_thread(scope, flow):
    _new_chain_thread(scope, flow)


def _history_turns(history):
    return [{"user": r["request"]["text"], "requirement": r.get("requirement_final"), "status": r.get("status")}
            for r in history if r.get("case_id") == "CHAIN_S2"]


def run_with_progress(lang, **kwargs):
    i = 0 if lang == "zh" else 1
    with st.status(T(lang, "working"), expanded=True) as box:
        def progress(stage, state="running"):
            if stage in STAGES:
                box.write("⏳ " + STAGES[stage][i])
        record = run_system2(progress=progress, **kwargs)
        box.update(label=STATUS.get(record["status"], (record["status"],) * 2)[i].format(n=record.get("revisions", 0)),
                   state="error" if record["status"] in ("error", "blocked") else "complete", expanded=False)
    return record


def render_chain(mode, model, api_key, lang="zh"):
    st.subheader(T(lang, "title"))
    st.caption(T(lang, "caption"))
    try:
        data = chain_snapshot()
    except OSError as exc:
        st.error(str(exc))
        return
    names = name_map(data, lang)
    branches = {b["id"]: names[b["id"]] for b in data["branches"]}
    products = {p["id"]: names[p["id"]] for p in data["products"]}
    stats = summary(data=data)
    cols = st.columns(4)
    cols[0].metric(T(lang, "branches"), len(branches))
    cols[1].metric(T(lang, "products"), len(products))
    cols[2].metric(T(lang, "low"), sum(r["low_stock_skus"] for r in stats["branches"]))
    cols[3].metric(T(lang, "zero"), sum(r["out_of_stock_skus"] for r in stats["branches"]))
    show_table(stats["branches"], lang, data)
    st.caption(T(lang, "notice"))

    threads = st.session_state.setdefault("chain_threads", [])
    if not threads:
        _new_chain_thread("all", "system2")
        threads = st.session_state["chain_threads"]
    st.sidebar.subheader(T(lang, "history"))
    for thread in reversed(threads):
        thread_cols = st.sidebar.columns([4, 1])
        thread_cols[0].button(thread["title"], key=f"chain_thread_{thread['id']}",
                              type="primary" if thread["id"] == st.session_state.get("chain_active_thread") else "secondary",
                              on_click=_activate_chain_thread, args=(thread["id"],), use_container_width=True)
        thread_cols[1].button("×", key=f"delete_chain_thread_{thread['id']}",
                              help=T(lang, "delete_chat"), on_click=_delete_chain_thread, args=(thread["id"],))

    scope = st.selectbox(T(lang, "scope"), ["all", *branches],
                         format_func=lambda b: T(lang, "all") if b == "all" else f"{b} · {branches[b]}", key="chain_scope")
    bids = None if scope == "all" else [scope]
    flow = st.radio(T(lang, "flow"), ["system2", "system1"], format_func=lambda f: T(lang, "s2" if f == "system2" else "s1"),
                    horizontal=True, key="chain_flow")
    thread = next((item for item in st.session_state["chain_threads"]
                   if item["id"] == st.session_state.get("chain_active_thread")), None)
    if thread is None or thread["scope"] != scope or thread["flow"] != flow:
        thread = _new_chain_thread(scope, flow)
    thread.setdefault("context_start", 0)
    thread.setdefault("effective_scope", None)
    thread.setdefault("effective_scope_active", False)
    if thread["effective_scope_active"] and thread["effective_scope"] != bids:
        selected_scope = thread["effective_scope"]
        effective_label = T(lang, "all") if selected_scope is None else ", ".join(selected_scope)
        st.caption(("本對話已確認營運範圍：" if lang == "zh" else "Confirmed scope for this chat: ")
                   + effective_label)
    history = thread["history"]

    pending = st.session_state.pop("chain_pending_choice", None)
    if pending and pending.get("thread_id") == thread["id"] and flow == "system2":
        try:
            record = run_with_progress(lang, text=pending["text"], mode=mode, model=model, api_key=api_key,
                                        ui_scope=pending["ui_scope"], previous=pending["previous"],
                                        choice={"requirement": pending["option"]["requirement"], "option_id": pending["option"]["id"]})
            history.append(record)
            if record["status"] in OK_STATUSES:
                thread["state"] = record["requirement_final"]
        except (ValueError, OSError) as exc:
            st.error(str(exc))

    st.markdown(f"### {T(lang, 'ask')}")
    st.caption(T(lang, "ask_hint"))
    if flow == "system2":
        with st.container(border=True):
            st.markdown(f"**{T(lang, 'state')}**")
            if thread["state"]:
                st.dataframe(requirement_rows(thread["state"], data, lang), hide_index=True, width="stretch")
                if st.button(T(lang, "new_req"), key=f"chain_new_requirement_{thread['id']}",
                             help=T(lang, "new_req_hint")):
                    thread["state"] = None
                    thread["context_start"] = len(history)
                    thread["effective_scope"] = None
                    thread["effective_scope_active"] = False
                    st.rerun()
            else:
                st.caption(T(lang, "no_state"))
    for index, record in enumerate(history):
        with st.chat_message("user"):
            st.write(record["request"]["text"])
        with st.chat_message("assistant"):
            if record.get("case_id") == "CHAIN_S2":
                latest = index == len(history) - 1
                render_s2(record, lang, key=f"chain_opt_{thread['id']}_{index}", on_choice=_choose if latest else None)
            else:
                render_s1(record, lang)
    with st.form("chain_chat_form", clear_on_submit=True):
        question = st.text_area(T(lang, "input"), key="chain_question", max_chars=4000)
        asked = st.form_submit_button(T(lang, "send"), type="primary")
    if asked:
        if mode == "live_llm" and (not api_key or not model):
            st.error("服務尚未完成設定，請聯絡管理員。" if lang == "zh" else "The service is not configured; contact the administrator.")
        elif not question.strip():
            st.warning("請先輸入問題。" if lang == "zh" else "Please type a question first.")
        else:
            try:
                if flow == "system2":
                    effective_scope = thread["effective_scope"] if thread["effective_scope_active"] else bids
                    record = run_with_progress(lang, text=question, mode=mode, model=model, api_key=api_key,
                                                ui_scope=effective_scope, previous=thread["state"],
                                                history=_history_turns(history[thread["context_start"]:]))
                    if record["status"] in OK_STATUSES:
                        thread["state"] = record["requirement_final"]
                else:
                    with st.spinner("…"):
                        turns = [{"user": r["request"]["text"], "tool": r.get("resolved_tool"),
                                  "arguments": r.get("resolved_arguments"), "answer": r["chat_answer"]["answer"]} for r in history]
                        record = run_chain_chat(question, mode, model, api_key, bids, turns)
                history.append(record)
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    if history:
        st.download_button(T(lang, "download"), json.dumps(history, ensure_ascii=False, indent=2),
                           file_name=f"chain-{flow}-{scope}.json", mime="application/json")
    if st.button(T(lang, "new_chat"), key=f"new_chain_chat_{thread['id']}"):
        _start_chain_thread(scope, flow)
        st.rerun()

    if flow == "system2":
        st.caption("🛡️ " + T(lang, "see_review"))
    render_inventory_filter(lang, data, bids, products)
    render_plan_form(lang, data, bids, products)


def render_inventory_filter(lang, data, bids, products):
    with st.expander(T(lang, "filter")):
        filter_products = st.multiselect(T(lang, "filter_products"), list(products), format_func=lambda p: f"{p} · {products[p]}",
                                         key="chain_filter_products")
        low = st.checkbox(T(lang, "low_only"), key="chain_low_only")
        rows = inventory(bids, filter_products or None, low, data)["rows"]
        show_table(rows, lang, data)
        st.download_button(T(lang, "download_inv"), json.dumps(rows, ensure_ascii=False, indent=2),
                           file_name="branch-inventory.json", mime="application/json")


def plan_csv(plans):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["scenario", "type", "branch_or_from", "to_branch", "product_id", "supplier_id", "quantity",
                     "unit_price", "subtotal", "lead_days"])
    for label, result in plans:
        for t in result["transfers"]:
            writer.writerow([label, "transfer", t["from_branch"], t["to_branch"], t["product_id"], "", t["quantity"], "", "", t["lead_days"]])
        for p in result["purchases"]:
            writer.writerow([label, "purchase", p["branch_id"], "", p["product_id"], p["supplier_id"], p["quantity"],
                             p["unit_price"], p["subtotal"], p["lead_days"]])
        for u in result["unmet_needs"]:
            writer.writerow([label, "unmet", u["branch_id"], "", u["product_id"], "", u["quantity"], "", "", ""])
    return "﻿" + buffer.getvalue()


def render_plan_form(lang, data, bids, products):
    st.markdown(f"### {T(lang, 'form')}")
    st.caption(T(lang, "form_caption"))
    with st.form("chain_plan_form"):
        selected_products = st.multiselect(T(lang, "plan_products"), list(products),
                                           format_func=lambda p: f"{p} · {products[p]}", key="chain_plan_products")
        budget_text = st.text_input(T(lang, "budget"), placeholder=T(lang, "budget_ph"), key="chain_budget")
        days = st.selectbox(T(lang, "days"), [1, 2, 3, 7, 14, 30], index=3, key="chain_days")
        fill = st.checkbox(T(lang, "fill"), key="chain_fill")
        transfers = st.checkbox(T(lang, "transfers"), value=True, key="chain_transfers")
        compare = st.checkbox(T(lang, "compare"), key="chain_compare")
        generate = st.form_submit_button(T(lang, "generate"))
    if generate:
        try:
            budget = float(money(budget_text.strip().replace(",", ""))) if budget_text.strip() else None
            args = {"branch_ids": bids, "product_ids": selected_products or None, "budget": budget,
                    "deadline_days": days, "fill_target": fill, "allow_transfers": transfers}
            variants = [(True, args | {"allow_transfers": True}), (False, args | {"allow_transfers": False})] if compare \
                else [(transfers, args)]
            plans = []
            with st.spinner("…"), MCPSession() as mcp:
                snapshot, _ = mcp.call("get_chain_catalog")
                sha = snapshot["data_sha256"]
                for allow, variant in variants:
                    result, _ = mcp.call("plan_chain_restock", {**variant, "expected_data_sha256": sha})
                    verification, _ = mcp.call("verify_chain_result", {"tool": "plan_chain_restock", "arguments": variant,
                                                                       "result": result, "expected_data_sha256": sha})
                    plans.append({"request": variant, "result": result, "verification": verification})
                traces = mcp.traces
            # Form plans are kept in the log too, not only in this browser session.
            saved = save_run({"case_id": "CHAIN_FORM", "source": "deterministic_form", "request": {"text": "form", "arguments": args,
                              "compare": compare}, "catalog": snapshot, "data_sha256": sha, "plans": plans, "mcp_trace": traces,
                              "raw_response": "", "metadata": {"response_status": "deterministic", "requested_model": None,
                                                               "returned_model": None, "error": None},
                              "latency_seconds": 0, "audit": None})
            st.session_state["chain_plan"] = {"plans": plans, "run_id": saved["id"], "compare": compare}
        except (ValueError, OSError) as exc:
            st.error(str(exc))
    plan = st.session_state.get("chain_plan")
    if plan:
        st.info(T(lang, "plan_info") + f" {T(lang, 'saved')} {plan['run_id'][:8]}.")
        first = plan["plans"][0]
        st.caption(("需求分店：" if lang == "zh" else "Branches: ") + ", ".join(first["result"]["branch_ids"])
                   + f" · {first['request']['deadline_days']} " + ("天" if lang == "zh" else "days") + " · "
                   + (f"NT${first['request']['budget']:,.2f}" if first["request"]["budget"] is not None
                      else ("無預算上限" if lang == "zh" else "no budget cap")))
        verified = [item for item in plan["plans"] if item["verification"]["verdict"] == "pass"]
        unverified = [item for item in plan["plans"] if item["verification"]["verdict"] != "pass"]
        if unverified:
            st.warning(T(lang, "plan_verification_failed"))
        columns = st.columns(len(plan["plans"])) if len(plan["plans"]) > 1 else [st.container()]
        labelled = []
        for column, item in zip(columns, plan["plans"]):
            label = T(lang, "with_transfers" if item["request"]["allow_transfers"] else "purchase_only")
            with column:
                if len(plan["plans"]) > 1:
                    st.markdown(f"#### {label}")
                if item["verification"]["verdict"] == "pass":
                    st.success(checks_summary(item["verification"], lang))
                    show_plan(item["result"], lang, data)
                else:
                    st.error(checks_summary(item["verification"], lang))
                    with st.expander(T(lang, "unverified_candidate")):
                        show_plan(item["result"], lang, data)
            if item["verification"]["verdict"] == "pass":
                labelled.append((label, item["result"]))
        if verified:
            st.caption(T(lang, "verified_download_note"))
            verified_plan = {**plan, "plans": verified}
            a, b = st.columns(2)
            a.download_button(T(lang, "download_plan"), json.dumps(verified_plan, ensure_ascii=False, indent=2),
                              file_name="chain-restock-plan.json", mime="application/json")
            b.download_button(T(lang, "download_csv"), plan_csv(labelled),
                              file_name="chain-restock-plan.csv", mime="text/csv")
