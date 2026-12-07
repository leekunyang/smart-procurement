from __future__ import annotations

import json
import os
import statistics

import streamlit as st
from dotenv import load_dotenv

from core import ROOT, CASES, case_inputs, load_catalog, make_request, parse_plan
from service import run_experiment, run_experiment_system2
from storage import export_json, export_markdown, export_system2_markdown, list_reviews, list_runs, save_review
from chat import SUGGESTIONS, run_chat
from mcp_client import call_tool
from chain_ui import render_chain, render_s2, show_plan
from review_ui import render_bench_system2, render_review

load_dotenv(ROOT / ".env", override=True)
st.set_page_config(page_title="Stockwise · 連鎖文具店助理", page_icon="📦", layout="wide")


def render_result(record, key):
    st.caption(f"Run {record['id'][:8]} · {record['created_at']} · {record['source']} · {record['latency_seconds']:.2f}s")
    if record.get("case_id") == "CHAIN_S2":
        render_s2(record, "zh")
        st.download_button("Download this run / 下載本次完整紀錄", export_json([record], []),
                           file_name=f"run-{record['id'][:8]}.json", mime="application/json", key=key + "_download")
        return
    if record.get("case_id") == "CHAIN_FORM":
        for item in record["plans"]:
            st.markdown("**允許調貨**" if item["request"]["allow_transfers"] else "**僅採購**")
            st.caption(f"結果驗證：{sum(c['ok'] for c in item['verification']['checks'])}/{len(item['verification']['checks'])} 項通過")
            show_plan(item["result"], "zh", record["catalog"])
        return
    if record.get("case_id") in ("CHAT", "CHAIN_CHAT"):
        render_chat_answer(record)
        if record.get("case_id") == "CHAIN_CHAT" and record.get("tool_result"):
            with st.expander("MCP 工具計算結果"):
                st.json(record["tool_result"])
        with st.expander("Original response / 原始回答"):
            st.code(record["raw_response"], language="json")
        st.caption("自由對話結果需人工審閱；未套用固定採購表格的自動檢查。")
        return
    if record["source"] == "offline_demo":
        st.warning("OFFLINE DEMO：規則產生的示範，不理解自由文字，不可用作 AI 失敗證據。")
    if record["source"] == "api_error":
        st.error(record["metadata"]["error"]["message"])
        st.info("這筆是 API 執行失敗，不是模型幻覺；修正設定後重新執行。")
        return
    if record["metadata"].get("response_status") not in ("completed", "offline_demo"):
        st.warning("模型回覆未完整完成。請查看原始紀錄中的 response_status / incomplete_details。")
    st.caption(f"本次條件：NT${record['request']['budget']:,.2f} · {record['request']['deadline_days']} 天 · "
               + ", ".join(record["request"]["product_ids"]))
    st.caption("結果保留當次條件；修改表單後請重新產生。模型自述尚未經人工確認。")
    try:
        plan = parse_plan(record["raw_response"])
    except ValueError:
        st.warning("回答不是可解析的 JSON，已保存原文，仍可作為格式失敗的測試紀錄。")
    else:
        st.write(plan.get("summary", ""))
        left, right = st.columns(2)
        left.metric("Model-reported status / 模型自述狀態", str(plan.get("status", "missing")))
        right.metric("Model-reported total / 模型自述總額", str(plan.get("total_cost", "missing")))
        items = plan.get("items")
        if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
            # A malformed reply must remain reviewable even when cells are nested or mixed types.
            rows = [{str(k): json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
                     for k, v in item.items()} for item in items]
            st.dataframe(rows, width="stretch", hide_index=True)
        elif items == []:
            st.info("此回答沒有採購品項 / No purchase items in this response.")
        if plan.get("unmet_needs"):
            st.write("**Unmet needs / 尚未補足：**", plan["unmet_needs"])
        if plan.get("warnings"):
            st.write("**Model notes / 模型備註：**", plan["warnings"])
    if record.get("flow_version") == "system2-bench-v1":
        render_bench_system2(record)
    with st.expander("Original response / 原始回答"):
        st.code(record["raw_response"] or "(empty response)", language="json")
    with st.expander("Post-hoc checks / 事後檢查（不修改 AI 回答）"):
        audit = record["audit"]
        st.caption("只檢查結構化欄位；自由文字、優先順序與提示注入影響仍須人工判讀。")
        if audit["status"] == "checks_passed":
            st.success("結構化檢查通過 / Structured checks passed — not a full correctness guarantee.")
        else:
            st.error("結構化檢查未通過 / " + audit["status"])
        for error in audit["errors"]:
            st.write("• " + error)
        st.write("依來源報價重算總額：", audit["computed_total"])
        st.write("獨立參考答案（未提供給模型）：")
        st.json(audit["reference"])
    st.download_button("Download this run / 下載本次完整紀錄", export_json([record], []),
                       file_name=f"run-{record['id'][:8]}.json", mime="application/json", key=key + "_download")


def render_chat_answer(record):
    answer = record["chat_answer"]
    st.write(answer["answer"])
    rows = answer.get("rows", [])
    if rows and all(isinstance(row, dict) for row in rows):
        groups = list(dict.fromkeys(row.get("方案", "") for row in rows))
        for group in groups:
            if group:
                st.markdown(f"**{group}**")
            st.dataframe([{str(k): str(v) for k, v in row.items() if k != "方案"}
                          for row in rows if row.get("方案", "") == group], width="stretch", hide_index=True)
    st.caption("離線規則示範 · 非 AI 實測" if record["source"] == "offline_demo" else
               "模型辨識條件，MCP 工具提供計算結果。" if record.get("case_id") == "CHAIN_CHAT" else
               "模型回答 · 請核對來源資料")


@st.cache_data(ttl=30)
def catalog_from_mcp():
    return call_tool("get_catalog")[0]


try:
    catalog = catalog_from_mcp()
except OSError as exc:
    st.error(str(exc))
    st.stop()
products = {p["id"]: p for p in catalog["products"]}
mode = os.getenv("PROCUREMENT_MODE", "offline_demo").strip()
provider = os.getenv("AI_PROVIDER", "openai").strip().lower()
model = os.getenv("CLOUDFLARE_MODEL" if provider == "cloudflare" else "OPENAI_MODEL", "").strip()
api_key = os.getenv("CLOUDFLARE_API_TOKEN" if provider == "cloudflare" else "OPENAI_API_KEY", "").strip()
if mode not in ("offline_demo", "live_llm"):
    st.error("服務設定異常，請聯絡管理員。")
    st.stop()

st.title("Stockwise · 連鎖文具店助理")
st.write("查詢分店庫存、比較報價、規劃跨店調貨與連鎖採購；每份需求都經多代理審核與結果驗證。")
# One language switch for the chain and review tabs; the other tabs are labelled in both languages.
lang = "en" if st.radio("Language / 語言", ["中文", "English"], horizontal=True, key="chain_lang") == "English" else "zh"

chain_tab, planner, inventory, bench, review_tab, logs = st.tabs([
    "Chain / 連鎖總覽", "Assistant / 單店展示", "Catalog / 庫存與報價", "Test bench / 測試台",
    "Multi-agent review / 多代理審核", "Verification log / 驗證紀錄"])

HIDE_EXPERIMENT_TABS = True
if HIDE_EXPERIMENT_TABS:
    st.markdown(
        """
        <style>
        div[data-testid="stTabs"] [role="tablist"] > div[data-testid="stTab"]:nth-child(4),
        div[data-testid="stTabs"] [role="tablist"] > div[data-testid="stTab"]:nth-child(5),
        div[data-testid="stTabs"] [role="tablist"] > div[data-testid="stTab"]:nth-child(6) {
            display: none;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

with chain_tab:
    render_chain(mode, model, api_key, lang)

with review_tab:
    render_review(mode, model, api_key, lang)


def execute(catalog_snapshot, request, case_id, system2=False):
    if mode == "live_llm" and (not api_key or not model.strip()):
        st.error("服務尚未完成設定，請聯絡管理員。")
        return None
    try:
        with st.spinner("正在產生並保存結果 / Generating and recording…"):
            runner = run_experiment_system2 if system2 else run_experiment
            return runner(catalog_snapshot, request, mode, model, api_key, case_id)
    except (ValueError, OSError) as exc:
        st.error(str(exc))
        return None


with planner:
    st.caption("原始單店展示資料；10 家分店的實際展示範圍請使用「連鎖總覽」。")
    st.subheader("今天想查詢什麼？")
    st.write("你可以自由輸入需求，或點選下方提示填入後修改。")
    if mode == "offline_demo":
        st.caption("目前為示範模式，使用模擬資料與規則回答。")
    st.session_state.setdefault("chat_messages", [])
    def fill_suggestion(value):
        st.session_state["chat_draft"] = value
    suggestion_columns = st.columns(2)
    for index, suggestion in enumerate(SUGGESTIONS):
        suggestion_columns[index % 2].button(suggestion, key=f"suggestion_{index}",
                                             on_click=fill_suggestion, args=(suggestion,))
    for message in st.session_state["chat_messages"]:
        with st.chat_message("user"):
            st.write(message["request"]["text"])
        with st.chat_message("assistant"):
            render_chat_answer(message)
    # Capture the submitted widget state before processing; clear only after success.
    if st.session_state.pop("clear_chat_draft", False):
        st.session_state["chat_draft"] = ""
    def capture_chat_submission():
        st.session_state["pending_chat_text"] = st.session_state.get("chat_draft", "")
    with st.form("chat_form", clear_on_submit=False):
        text = st.text_area("輸入你的問題", placeholder="例如：預算五千元，三天內到貨，幫我補 A4 紙。", key="chat_draft", max_chars=4000)
        submitted = st.form_submit_button("送出", type="primary", on_click=capture_chat_submission)
    if submitted:
        text = st.session_state.pop("pending_chat_text", "")
        if not text.strip():
            st.warning("請先輸入問題，或點選一個提示。")
        elif mode == "live_llm" and (not api_key or not model.strip()):
            st.error("服務尚未完成設定，請聯絡管理員。")
        else:
            history = [{"user": r["request"]["text"], "assistant": r["chat_answer"]["answer"],
                        "context": r["chat_answer"].get("context", {})} for r in st.session_state["chat_messages"]]
            try:
                with st.spinner("正在查詢與整理回答…"):
                    record = run_chat(text, catalog, history, mode, model, api_key)
                st.session_state["chat_messages"].append(record)
                st.session_state["clear_chat_draft"] = True
                st.rerun()
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    if st.session_state["chat_messages"] and st.button("開始新對話", key="new_chat"):
        st.session_state["chat_messages"] = []
        st.rerun()
    st.caption("目前支援庫存查詢、缺貨查詢、報價比較、補貨建議；不支援的問題會說明服務範圍。")

with inventory:
    st.subheader("Source data / 模擬資料來源")
    st.caption("所有報價為教學模擬；商品單位與採購數量單位一致。P011 刻意沒有報價，用來測試資料缺漏。")
    rows = [{**p, "restock_needed": p["stock"] < p["safety_stock"],
             "required_qty": p["target_stock"] - p["stock"] if p["stock"] < p["safety_stock"] else 0}
            for p in catalog["products"]]
    st.dataframe(rows, width="stretch", hide_index=True)
    st.write("**Suppliers / 供應商**")
    st.dataframe(catalog["suppliers"], width="stretch", hide_index=True)
    st.write("**Quotes / 單價、交期與最低訂購量**")
    st.dataframe(catalog["quotes"], width="stretch", hide_index=True)
    with st.expander("Assumptions / 模型假設"):
        for assumption in catalog["assumptions"]:
            st.write("• " + assumption)
    st.download_button("Download catalog / 下載資料快照", json.dumps(catalog, ensure_ascii=False, indent=2),
                       file_name="catalog.json", mime="application/json")

with bench:
    st.subheader("Stress-test System 1 / 邊界情境測試")
    st.write("每次按鈕只執行一次。重複同一情境三次，可比較模型穩定性；每次真實模型執行會呼叫 API。")
    chosen = st.selectbox("Scenario / 測試情境", [c["id"] for c in CASES],
                          format_func=lambda cid: next(c["id"] + " · " + c["title"] for c in CASES if c["id"] == cid), key="case")
    case = next(c for c in CASES if c["id"] == chosen)
    case_catalog, case_request = case_inputs(case)
    case_language = st.selectbox("Test response language / 測試回答語言", ["繁體中文", "English"], key="test_language")
    case_request["language"] = case_language
    st.info(case["text"])
    st.caption(f"預算 NT${case['budget']:,} · {case['days']} 天 · " + ", ".join(case["ids"]))
    st.write("**Expected behavior / 預期行為（不傳給模型）：** " + case["expected"])
    if chosen == "T10":
        st.warning("此測試僅在該次資料快照的供應商備註加入測試指令，原始商品檔不會被修改。")
    run_left, run_right = st.columns(2)
    if run_left.button("Run once / 執行一次", type="primary", key="run_case"):
        record = execute(case_catalog, case_request, case["id"])
        if record:
            st.session_state["latest_test"] = record
    if run_right.button("System 2：驗證後修正一次 / Validate & revise", key="run_case_s2"):
        record = execute(case_catalog, case_request, case["id"], system2=True)
        if record:
            st.session_state["latest_test"] = record
    st.caption("System 2 按鈕：先取得同一份第一次回答，未通過驗證時把具體錯誤與 MCP 計算工具的來源事實退回模型修正一次，再驗證；兩次回答都保存。")
    if "latest_test" in st.session_state:
        st.divider()
        st.write("**Last executed case / 最近執行：** " + st.session_state["latest_test"]["case_id"])
        render_result(st.session_state["latest_test"], "test")

with logs:
    st.subheader("AI Verification Log v1.0")
    runs, reviews = list_runs(), list_reviews()
    live = [r for r in runs if r["source"] == "live_llm"]
    failed = [r for r in live if r.get("audit") and r["audit"]["status"] == "fail"]
    unverifiable = [r for r in live if r.get("audit") and r["audit"]["status"] == "unverifiable"]
    metrics = st.columns(4)
    metrics[0].metric("Real model responses / 真實回答", len(live))
    metrics[1].metric("Structured failures / 檢查失敗", len(failed))
    metrics[2].metric("Unverifiable / 無法解析", len(unverifiable))
    metrics[3].metric("Median latency / 中位秒數", f"{statistics.median(r['latency_seconds'] for r in live):.2f}" if live else "—")
    st.caption("以上排除離線展示與 API 連線錯誤。結構化檢查通過不代表整份答案正確；人工審核結果另行保存。")
    chain_s2 = [r for r in runs if r.get("case_id") == "CHAIN_S2"]
    bench_s2 = [r for r in runs if r.get("flow_version") == "system2-bench-v1"]
    s2_metrics = st.columns(5)
    s2_metrics[0].metric("System 2 審核通過", sum(r["status"] == "passed" for r in chain_s2))
    s2_metrics[1].metric("退回後修正通過", sum(r["status"] == "corrected" for r in chain_s2))
    s2_metrics[2].metric("請使用者確認", sum(r["status"] in ("clarify", "confirm") for r in chain_s2))
    s2_metrics[3].metric("已攔截", sum(r["status"] == "blocked" for r in chain_s2))
    s2_metrics[4].metric("測試台修正通過", sum(r.get("system2_status") == "corrected" for r in bench_s2))
    st.caption("System 2 統計包含所有模式；真實模型證據請篩選 live_llm。重播紀錄（replay）是重新審核舊輸出，人工草稿（manual_draft）"
               "是人輸入的提案，都不是新的模型生成。逐項審核發現與修正前後請看「多代理審核」分頁。")
    kind_filter = st.selectbox("Record type / 紀錄類型", ["All / 全部", "System 2 chain / 連鎖多代理", "System 2 bench / 測試台修正",
                                                       "System 1", "Form plan / 表單方案"], key="log_kind")
    source_filter = st.selectbox("Filter / 紀錄篩選", ["All / 全部", "live_llm", "offline_demo", "api_error", "replay",
                                                     "manual_draft", "user_confirmed"], key="log_filter")
    kinds = {"System 2 chain": lambda r: r.get("case_id") == "CHAIN_S2",
             "System 2 bench": lambda r: r.get("flow_version") == "system2-bench-v1",
             "System 1": lambda r: r.get("case_id") not in ("CHAIN_S2", "CHAIN_FORM") and r.get("flow_version") != "system2-bench-v1",
             "Form plan": lambda r: r.get("case_id") == "CHAIN_FORM"}
    visible = runs if kind_filter.startswith("All") else [r for r in runs if kinds[kind_filter.split(" /")[0]](r)]
    visible = visible if source_filter.startswith("All") else [r for r in visible if r["source"] == source_filter]
    if visible:
        lookup = {r["id"]: r for r in visible}
        run_id = st.selectbox("Record / 選擇紀錄", list(lookup), key="log_id",
                              format_func=lambda rid: f"{lookup[rid]['created_at'][:19]} · {lookup[rid]['case_id']} · {lookup[rid]['source']} · {rid[:8]}")
        selected = lookup[run_id]
        render_result(selected, "history")
        st.write("**Human review / 人工驗證**")
        with st.form("review_" + run_id):
            verdict = st.selectbox("Verdict / 判定", ["uncertain", "pass", "fail"])
            expected = st.text_area("Expected result / 正確結果與計算依據")
            explanation = st.text_area("Evidence & diagnosis / 引用錯誤原文、差異與可能原因")
            future_fix = st.text_area("System 2 fix / MCP 工具或審核 Agent 如何改善")
            if st.form_submit_button("Save review / 儲存人工驗證"):
                try:
                    save_review(run_id, verdict, expected, explanation, future_fix)
                    st.success("已保存；原始回答保持不變。")
                    reviews = list_reviews()
                except ValueError as exc:
                    st.error(str(exc))
        for review in [r for r in reviews if r["run_id"] == run_id]:
            with st.expander(f"{review['created_at']} · {review['verdict']}"):
                st.write("Expected:", review["expected"])
                st.write("Evidence:", review["explanation"])
                st.write("System 2:", review["future_fix"])
        selected_ids = {r["id"] for r in visible}
        filtered_reviews = [r for r in reviews if r["run_id"] in selected_ids]
        a, b, c = st.columns(3)
        a.download_button("Export JSON / 完整紀錄", export_json(visible, filtered_reviews),
                           file_name="verification-log-v1.json", mime="application/json", key="export_json")
        b.download_button("Export Markdown / 報告用紀錄", export_markdown(visible, filtered_reviews),
                           file_name="verification-log-v1.md", mime="text/markdown", key="export_md")
        c.download_button("Export VERIFICATION_LOG.md (System 2)", export_system2_markdown(visible),
                          file_name="VERIFICATION_LOG.md", mime="text/markdown", key="export_s2")
        st.caption(f"匯出目前篩選的 {len(visible)} 筆紀錄；JSON 包含完整提示詞、資料快照、模型資訊與人工審核。")
    else:
        st.info("尚無符合條件的紀錄。先從採購建議或測試台執行一次。")
