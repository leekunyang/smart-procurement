"""Multi-agent review module (System 2): one place to see review and correction on their own.

Every draft goes through the same steps, whoever wrote it: rule review (MCP check_request_scope),
an independent review agent, at most one revision by the planning agent, MCP execution and result
verification. A draft can come from the planning agent, a live System 1 call, a recorded System 1
error, or a hand-written JSON proposal. The single-store test bench uses the same idea: validator
feedback and one revision. The module also shows the correction history and exports it.
"""
from __future__ import annotations

import json
from collections import Counter

import streamlit as st

import agents
from chain_assistant import run_chain_chat
from chain_ui import STATUS, chain_snapshot, name_map, render_s1, render_s2, run_with_progress
from core import CASES, ROOT, case_inputs
from pipeline import MAX_REVISIONS
from requirement import Requirement
from review_rules import format_value
from service import BENCH_FLOW_VERSION, run_experiment_system2
from storage import export_json, export_system2_markdown, list_runs

SOURCES = ("planner", "system1", "manual", "recorded", "bench")
TEXT = {
    "zh": {
        "title": "多代理審核與自動修正（System 2）",
        "intro": "任何一份需求草稿，不論來自規劃 Agent、System 1 或人工輸入，都要先通過規則審核與獨立審核 Agent；"
                 "有錯最多退回修正一次，模糊或衝突就問使用者，修正後仍錯就攔截。通過後才呼叫 MCP 工具，"
                 "結果再用同一份資料快照重算驗證。模型只負責理解文字，庫存與金額一律由 MCP 工具計算。",
        "offline": "目前為離線示範模式：規劃與審核由規則代替，修正也是規則套用，不是 AI 實測。",
        "agents": "參與審核的 Agent 與工具",
        "workbench": "審核工作台", "source": "草稿來源",
        "sources": {"planner": "規劃 Agent 依需求起草", "system1": "System 1 即時輸出 → 交給 System 2 審核",
                    "manual": "貼上任一份草稿（JSON）來審核", "recorded": "重播已紀錄的 System 1 錯誤",
                    "bench": "單店採購方案：驗證後修正（測試台情境）"},
        "source_help": {
            "planner": "完整的 System 2：規劃 Agent 起草，兩道審核把關。",
            "system1": "先用 System 1（單次路由，沒有審核）處理同一句話，再把它的輸出當成草稿交給 System 2 審核，"
                       "可以直接比較兩者。為了公平，這裡固定使用全部分店範圍、單輪需求。",
            "manual": "審核不綁定規劃 Agent：任何人或任何系統寫的草稿都能送審。預設是一份錯誤草稿"
                      "（A4 紙被寫成信封 P012），可以自行修改，看審核能不能抓到。",
            "recorded": "使用 10/31 與 12/06 實測時保存的 System 1 錯誤輸出；草稿不是本次生成，審核與修正是本次執行。",
            "bench": "模型自己寫出單店採購方案（品項、數量、金額）。驗證器用 MCP 工具 validate_purchase_plan 的同一套檢查"
                     "找出錯誤，連同 MCP 計算的來源事實退回模型修正一次，再驗證一次；兩次回答都保存。",
        },
        "text": "使用者原文", "scope": "畫面上的分店範圍", "all": "全部 10 家分店",
        "previous": "上一輪需求（選填，JSON；測試追問時使用）", "previous_short": "上一輪需求", "draft": "要審核的草稿（JSON）",
        "run": "開始審核", "running_s1": "System 1 處理中…", "result": "審核結果", "flow": "處理流程",
        "legend": "綠色＝通過；紅色＝發現錯誤或攔截；橘色＝退回修正或詢問使用者；藍色＝MCP 執行；灰色＝無法解析或略過。",
        "s1_alone": "System 1 單獨執行時的回答（沒有審核）", "bad_previous": "上一輪需求不是有效的 JSON 需求：",
        "not_configured": "服務尚未完成設定，請聯絡管理員。", "empty": "請先輸入使用者原文。",
        "bench_case": "測試情境", "bench_expected": "預期行為（不傳給模型）：",
        "bench_offline": "單店方案的驗證後修正需要真實模型：要修正的是模型自己寫的方案，離線規則沒有可修正的模型輸出。",
        "history": "修正紀錄與統計", "history_source": "紀錄來源",
        "filters": {"all": "全部", "live_llm": "真實模型", "replay": "重播歷史錯誤", "manual_draft": "人工草稿",
                    "user_confirmed": "使用者選擇", "offline_demo": "離線示範（非 AI）", "api_error": "API 錯誤"},
        "m_total": "審核次數", "m_passed": "第一次即通過", "m_corrected": "退回後修正通過", "m_asked": "詢問使用者",
        "m_blocked": "攔截未執行", "m_overruled": "審核 Agent 意見被規則否決",
        "b_passed": "測試台：第一次即通過", "b_corrected": "測試台：修正後通過", "b_blocked": "測試台：修正後仍錯，攔截",
        "findings": "審核發現的問題類型", "code": "類型", "meaning": "說明", "count": "次數",
        "corrections": "退回、詢問與攔截的紀錄", "detail": "查看單筆完整過程", "none": "目前篩選條件下沒有紀錄。",
        "export_md": "匯出 VERIFICATION_LOG.md", "export_json": "匯出 JSON",
        "export_note": "匯出目前篩選的連鎖審核紀錄與測試台修正紀錄；離線示範不是 AI 證據。",
        "cols": ("時間", "紀錄", "來源", "草稿來源", "原文", "結果", "發現", "修正前", "修正後"),
    },
    "en": {
        "title": "Multi-agent review and correction (System 2)",
        "intro": "Every requirement draft, whether from the planning agent, System 1 or a person, must pass the rule review and an "
                 "independent review agent. A wrong draft is sent back for one correction; an ambiguous or conflicting one becomes a "
                 "question; one still wrong after the correction is blocked. Only then does an MCP tool run, and its result is "
                 "recomputed from the same data snapshot. The model only reads the text; stock and money always come from MCP tools.",
        "offline": "Offline demo mode: rules stand in for the planning and review agents, and corrections are rule-based. Not AI evidence.",
        "agents": "Agents and tools in the review",
        "workbench": "Review workbench", "source": "Draft source",
        "sources": {"planner": "Planning agent drafts it", "system1": "Live System 1 output → reviewed by System 2",
                    "manual": "Paste any draft (JSON) for review", "recorded": "Replay a recorded System 1 error",
                    "bench": "Single-store purchase plan: validate and revise (test bench)"},
        "source_help": {
            "planner": "The full System 2: the planning agent drafts, two reviews guard the result.",
            "system1": "System 1 (one routing call, no review) handles the same sentence first; its output then goes to System 2 as the "
                       "draft, so the two can be compared directly. For a fair comparison this uses all branches and a single turn.",
            "manual": "The review is not tied to the planning agent: a draft written by anyone or any system can be reviewed. The default "
                      "is a wrong draft (A4 paper written as envelopes P012); edit it and see whether the review catches it.",
            "recorded": "System 1 errors saved during the Oct 31 and Dec 6 runs. The draft was not generated now; the review and "
                        "correction run now.",
            "bench": "The model writes a single-store purchase plan itself (items, quantities, money). The validator (same checks as the MCP "
                     "tool validate_purchase_plan) finds the errors and sends them back once with source facts from the MCP "
                     "calculation; the revision is validated again. Both answers are kept.",
        },
        "text": "User text", "scope": "On-screen branch scope", "all": "All 10 branches",
        "previous": "Previous requirement (optional JSON, for follow-ups)", "previous_short": "Previous requirement",
        "draft": "Draft to review (JSON)",
        "run": "Run the review", "running_s1": "System 1 is working…", "result": "Review result", "flow": "Flow",
        "legend": "Green = passed; red = error found or blocked; orange = sent back or asking the user; blue = MCP run; grey = unreadable or skipped.",
        "s1_alone": "What System 1 alone answered (no review)", "bad_previous": "The previous requirement is not a valid JSON requirement: ",
        "not_configured": "The service is not configured; contact the administrator.", "empty": "Please type the user text first.",
        "bench_case": "Scenario", "bench_expected": "Expected behaviour (not sent to the model): ",
        "bench_offline": "Validate-and-revise needs the live model: it corrects a plan the model wrote, and offline rules have no model output to correct.",
        "history": "Correction history and statistics", "history_source": "Record source",
        "filters": {"all": "All", "live_llm": "Live model", "replay": "Replayed errors", "manual_draft": "Hand-written drafts",
                    "user_confirmed": "User choices", "offline_demo": "Offline demo (not AI)", "api_error": "API errors"},
        "m_total": "Reviews", "m_passed": "Passed first time", "m_corrected": "Passed after correction", "m_asked": "Asked the user",
        "m_blocked": "Blocked", "m_overruled": "Review-agent findings overruled",
        "b_passed": "Bench: passed first time", "b_corrected": "Bench: corrected", "b_blocked": "Bench: still wrong, blocked",
        "findings": "Problems found by the review", "code": "Type", "meaning": "Meaning", "count": "Count",
        "corrections": "Records sent back, asked or blocked", "detail": "Full process of one record", "none": "No records match the filter.",
        "export_md": "Export VERIFICATION_LOG.md", "export_json": "Export JSON",
        "export_note": "Exports the filtered chain reviews and bench corrections; offline demos are not AI evidence.",
        "cols": ("Time", "Run", "Source", "Draft from", "Text", "Outcome", "Findings", "Before", "After"),
    },
}
CODES = {
    "PRODUCT_MISMATCH": ("商品與原文不符", "Product differs from the words"),
    "BRANCH_MISMATCH": ("分店與原文不符（例如漏店、多店）", "Branches differ from the words (missing or extra)"),
    "ACTION_MISMATCH": ("功能與原文不符", "Action differs from the words"),
    "CONDITION_MISMATCH": ("預算、期限、補滿或調貨條件與原文不符", "Budget, deadline, top-up or transfer setting differs"),
    "UNREQUESTED_CHANGE": ("追問時改了使用者沒提到的欄位", "A follow-up changed a field the user did not mention"),
    "MISSED_REQUEST": ("漏掉使用者要求的項目", "Something the user asked for is missing"),
    "INVALID_ID": ("ID 不存在", "An ID does not exist"),
    "UNSUPPORTED_VALUE": ("沒有依據的值", "A value with no basis"),
    "UNKNOWN_PRODUCT": ("資料中沒有這項商品", "Product not in the catalog"),
    "UNKNOWN_BRANCH": ("資料中沒有這家分店", "Branch not in the data"),
    "AMBIGUOUS_PRODUCT": ("商品說法模糊（例如「筆」）", "Ambiguous product (e.g. “pen”)"),
    "AMBIGUOUS_BRANCH": ("分店說法模糊", "Ambiguous branch"),
    "UI_SCOPE_CONFLICT": ("文字與畫面選擇的分店衝突", "Text and on-screen branch disagree"),
    "INVALID_CONDITION": ("預算或期限超出允許範圍", "Budget or deadline out of range"),
    "MODEL_FORMAT": ("輸出不是有效的結構化需求", "Output is not a valid structured requirement"),
    "AGENT_FINDING": ("審核 Agent 的意見（採納）", "Review-agent finding (accepted)"),
    "AGENT_FINDING_OVERRULED": ("審核 Agent 的意見（規則已確認該欄位，否決）", "Review-agent finding (overruled by the rules)"),
    "AGENT_QUESTION": ("審核 Agent 提出的問題", "Question raised by the review agent"),
}
ORIGIN = {None: ("規劃 Agent", "Planning agent"), "recorded": ("System 1 歷史紀錄", "Recorded System 1"),
          "system1_live": ("System 1 即時", "Live System 1"), "manual": ("人工草稿", "Hand-written"),
          "choice": ("使用者選擇", "User choice")}
SHORT_DRAFT = {"recorded": ("System 1 歷史草稿", "Recorded System 1 draft"),
               "system1_live": ("System 1 草稿", "System 1 draft"), "manual": ("人工草稿", "Hand-written draft")}
# Default text and draft per source; the manual default is the October C01 error (A4 paper → envelopes P012).
DEFAULTS = {
    "planner": ("比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出", ""),
    "system1": ("比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出", ""),
    "manual": ("比較 B001 和 B006 的 A4 紙庫存", '{"action": "inventory", "branch_ids": ["B001", "B006"], "product_ids": ["P012"]}'),
}


def T(lang, key):
    return TEXT[lang][key]


def replay_cases():
    return json.loads((ROOT / "data" / "system1_replays.json").read_text(encoding="utf-8"))["cases"]


def summarize(req, data, lang):
    if not req:
        return "—"
    keys = ("action", "branch_ids", "product_ids") + (("budget", "deadline_days", "fill_target", "allow_transfers")
                                                      if req["action"] == "restock" else ())
    return ("；" if lang == "zh" else "; ").join(format_value(k, req[k], data, lang) for k in keys)


def finding_codes(record):
    codes = []
    for step in record["steps"]:
        if step["stage"] != "review":
            continue
        codes += [i["code"] for i in step.get("issues", [])]
        codes += [i["code"] for i in step.get("active_issues", [])]
        codes += ["AGENT_FINDING_OVERRULED"] * len(step.get("overruled_issues", []))
    return codes


def origin(record):
    if record["request"].get("choice"):
        return "choice"
    return (record["request"].get("replay") or {}).get("kind", "recorded") if record["request"].get("replay") else None


def stage_strip(record, lang):
    """One line of coloured badges: each agent's outcome and the controller's decision after each review."""
    i = 0 if lang == "zh" else 1
    steps, badges = record["steps"], []
    for n, step in enumerate(steps):
        agent, stage = step.get("agent"), step["stage"]
        if agent == "planner":
            label = SHORT_DRAFT[step.get("draft_kind", "recorded")][i] if step.get("replayed") else \
                (("規劃 Agent 初稿", "Planner draft") if stage == "plan" else ("規劃 Agent 修正稿", "Planner revision"))[i]
            badges.append(("green" if step.get("status") == "ok" else "red", label if step.get("status") == "ok"
                           else label + ("：格式錯誤", ": format error")[i]))
        elif agent == "rules" and stage == "review":
            count = len(step["issues"])
            badges.append(({"pass": "green", "revise": "red", "clarify": "orange"}[step["verdict"]],
                           ("規則審核", "Rules")[i] + ((f"：{count} 項問題", f": {count} issue(s)")[i] if count else " ✓")))
        elif agent == "reviewer":
            if step.get("status") != "ok":
                badges.append(("gray", ("審核 Agent：無法解析", "Review agent: unreadable")[i]))
            else:
                active, overruled = len(step.get("active_issues", [])), len(step.get("overruled_issues", []))
                text = ("審核 Agent", "Review agent")[i] + ((f"：{active} 項問題", f": {active} issue(s)")[i] if active else " ✓")
                if overruled:
                    text += (f"（{overruled} 項被否決）", f" ({overruled} overruled)")[i]
                badges.append(("red" if active else "green", text))
        elif stage == "execute":
            badges.append(("blue", f"MCP · {step['tool']}"))
        elif stage == "verify":
            passed = sum(c["ok"] for c in step["checks"])
            badges.append(("green" if step["verdict"] == "pass" else "red",
                           ("結果驗證", "Result check")[i] + f" {passed}/{len(step['checks'])}"))
        elif stage == "user_choice":
            badges.append(("violet", ("使用者選擇", "User choice")[i]))
        following = steps[n + 1] if n + 1 < len(steps) else None
        if stage == "review" and (following is None or following["stage"] != "review"):
            if following and following["stage"] == "revise":
                badges.append(("orange", ("控制器：退回修正", "Controller: send back")[i] + f" {step.get('attempt', 0) + 1}/{MAX_REVISIONS}"))
            elif following and following["stage"] == "execute":
                badges.append(("green", ("控制器：放行", "Controller: go")[i]))
            else:
                decision = {"clarify": ("orange", ("控制器：詢問使用者", "Controller: ask the user")),
                            "confirm": ("orange", ("控制器：請使用者確認", "Controller: confirm first")),
                            "blocked": ("red", ("控制器：攔截", "Controller: block")),
                            "help": ("gray", ("控制器：說明服務範圍", "Controller: explain scope"))}.get(record["status"])
                if decision:
                    badges.append((decision[0], decision[1][i]))
    if record["status"] == "error" and record.get("error"):
        badges.append(("red", record["error"]["code"]))
    st.markdown(" → ".join(f":{color}-badge[{text.replace('[', '(').replace(']', ')')}]" for color, text in badges))


def render_bench_system2(record, lang="zh"):
    zh = lang == "zh"
    status = record.get("system2_status")
    labels = {"passed": ("✅ 第一次回答即通過驗證，不需修正", "✅ First answer passed; no correction needed"),
              "corrected": ("🔁 驗證退回一次，修正後通過", "🔁 Sent back once; passed after correction"),
              "blocked": ("⛔ 修正後仍未通過，已攔截", "⛔ Still failing after correction; blocked"),
              "api_error": ("⚠️ 修正時 API 失敗", "⚠️ API failed during the revision")}
    label = labels.get(status, (status, status))[0 if zh else 1]
    if status in ("passed", "corrected"):
        st.success(f"System 2：{label}" if zh else f"System 2: {label}")
    else:
        st.error(f"System 2：{label}" if zh else f"System 2: {label}")
    planner = [a for a in record.get("attempts", []) if a["role"] == "planner"]
    if len(planner) > 1:
        left, right = st.columns(2)
        titles = ("第一次回答（System 1）", "修正後回答") if zh else ("First answer (System 1)", "Revised answer")
        for column, attempt, title in ((left, planner[0], titles[0]), (right, planner[-1], titles[1])):
            with column:
                st.markdown(f"**{title}** · {attempt['audit']['status']}")
                for error in attempt["audit"]["errors"]:
                    st.write("• " + error)
                if not attempt["audit"]["errors"]:
                    st.write("結構化檢查全部通過" if zh else "All structured checks passed")
                st.code(attempt["raw_response"] or "(empty)", language="json")
    st.caption("驗證器與 MCP 工具 validate_purchase_plan 相同邏輯，針對提供給模型的同一份快照；第一次回答原文保留不覆寫。" if zh else
               "The validator is the same logic as the MCP tool validate_purchase_plan, on the exact snapshot given to the model; "
               "the first answer is kept unchanged.")


def render_agents(mode, model, lang):
    zh = lang == "zh"
    live = mode == "live_llm"
    planner = agents.agent_model("planner", model) if live else ("離線規則" if zh else "offline rules")
    reviewer = agents.agent_model("reviewer", model) if live else ("離線不呼叫" if zh else "not called offline")
    cards = [
        ("🧭", ("需求規劃 Agent", "Planning agent"),
         ("把文字轉成結構化需求；追問只改提到的欄位；被退回時依審核意見修正。",
          "Turns text into a structured requirement; a follow-up changes only what it mentions; revises when sent back."),
         f"LLM · {planner} · {agents.PLANNER_VERSION}"),
        ("📏", ("規則審核", "Rule review"),
         ("逐欄比對草稿與原文、上一輪需求、畫面範圍：錯商品、漏店、未要求的變更、未知或模糊項目。",
          "Checks each field against the words, the previous requirement and the screen: wrong product, missing branch, "
          "unrequested change, unknown or ambiguous items."),
         "MCP · check_request_scope"),
        ("🔎", ("獨立審核 Agent", "Independent review agent"),
         ("另一個模型呼叫、另一份提示詞，重新讀原文挑錯；規則已確認的欄位上的意見會被否決並保留紀錄。",
          "A separate model call with its own prompt re-reads the text; findings on fields the rules already confirmed are overruled and kept."),
         f"LLM · {reviewer} · {agents.REVIEWER_VERSION}"),
        ("🎛️", ("控制器", "Controller"),
         ("通過才執行；有錯退回修正一次；模糊或衝突就問使用者；修正後仍錯就攔截，不會無限重試。",
          "Runs only what passed; sends a wrong draft back once; asks when ambiguous; blocks if still wrong. No endless retries."),
         f"pipeline.py · max {MAX_REVISIONS} revision"),
        ("🧮", ("結果驗證", "Result verification"),
         ("用同一份資料快照重算報價、金額、預算、期限、調貨與庫存；不符就攔截，不會自行修補。",
          "Recomputes quotes, totals, budget, deadline, transfers and stock from the same snapshot; blocks on mismatch, never patches."),
         "MCP · verify_chain_result"),
    ]
    i = 0 if zh else 1
    for column, (icon, name, text, impl) in zip(st.columns(len(cards)), cards):
        with column.container(border=True):
            st.markdown(f"**{icon} {name[i]}**")
            st.caption(text[i])
            st.caption(f"`{impl}`")


def _parse_previous(raw, lang):
    if not raw.strip():
        return None
    try:
        return Requirement.model_validate(json.loads(raw)).model_dump()
    except ValueError as exc:
        raise ValueError(T(lang, "bad_previous") + str(exc).splitlines()[0]) from exc


def _choose(record, option):
    st.session_state["review_pending_choice"] = {"text": record["request"]["text"], "option": option,
                                                 "ui_scope": record["request"].get("ui_branch_scope"),
                                                 "previous": record["request"].get("previous_requirement")}


def render_workbench(mode, model, api_key, lang):
    zh = lang == "zh"
    configured = mode != "live_llm" or (api_key and model)
    pending = st.session_state.pop("review_pending_choice", None)
    if pending and configured:
        try:
            st.session_state["review_latest"] = {"record": run_with_progress(
                lang, text=pending["text"], mode=mode, model=model, api_key=api_key, ui_scope=pending["ui_scope"],
                previous=pending["previous"], choice={"requirement": pending["option"]["requirement"],
                                                      "option_id": pending["option"]["id"]}), "s1": None}
        except (ValueError, OSError) as exc:
            st.error(str(exc))
    source = st.radio(T(lang, "source"), SOURCES, format_func=lambda s: T(lang, "sources")[s], key="review_source")
    st.caption(T(lang, "source_help")[source])
    if source == "bench":
        render_bench_source(mode, model, api_key, lang)
        return
    data = chain_snapshot()
    names = name_map(data, lang)
    scope, previous_raw, draft = None, "", None
    with st.container(border=True):
        if source == "recorded":
            cases = replay_cases()
            chosen = st.selectbox(T(lang, "sources")["recorded"], [c["id"] for c in cases], key="review_replay_case",
                                  format_func=lambda cid: next(c["label_zh" if zh else "label_en"] for c in cases if c["id"] == cid))
            case = next(c for c in cases if c["id"] == chosen)
            text, draft = case["text"], case["raw"]
            st.write(f"{T(lang, 'text')}：{text}" if zh else f"{T(lang, 'text')}: {text}")
            if case["previous"]:
                st.caption(T(lang, "previous_short") + ("：" if zh else ": ") + summarize(case["previous"], data, lang))
                previous_raw = json.dumps(case["previous"], ensure_ascii=False)
            st.code(draft, language="json")
            st.caption(case["provenance"] + " · " + case["model"])
        else:
            default_text, default_draft = DEFAULTS[source]
            text = st.text_area(T(lang, "text"), value=default_text, key=f"review_text_{source}", max_chars=2000)
            if source != "system1":
                choice = st.selectbox(T(lang, "scope"), ["all", *[b["id"] for b in data["branches"]]], key=f"review_scope_{source}",
                                      format_func=lambda b: T(lang, "all") if b == "all" else f"{b} · {names[b]}")
                scope = None if choice == "all" else [choice]
                previous_raw = st.text_area(T(lang, "previous"), key=f"review_previous_{source}", height=68,
                                            placeholder='{"action": "restock", "branch_ids": ["B001"], "product_ids": ["P001"], '
                                                        '"budget": 5000, "deadline_days": 3, "fill_target": true, "allow_transfers": true}')
            if source == "manual":
                draft = st.text_area(T(lang, "draft"), value=default_draft, key="review_draft", height=100)
        run = st.button(T(lang, "run"), type="primary", key="review_run")
    if run:
        if not configured:
            st.error(T(lang, "not_configured"))
        elif not text.strip():
            st.warning(T(lang, "empty"))
        else:
            try:
                previous = _parse_previous(previous_raw, lang)
                s1, replay = None, None
                if source == "system1":
                    with st.spinner(T(lang, "running_s1")):
                        s1 = run_chain_chat(text, mode, model, api_key, None, [])
                    if s1["source"] == "api_error":
                        st.error(s1["chat_answer"]["answer"])
                        return
                    meta = s1["metadata"]
                    replay = {"raw": s1["raw_response"], "label": "S1-" + s1["id"][:8], "kind": "system1_live",
                              "model": meta.get("returned_model") or meta.get("requested_model"),
                              "provenance": f"System 1 run {s1['id']} (chain-router-v1), generated in this session"}
                elif source == "manual":
                    replay = {"raw": draft, "label": "manual", "kind": "manual", "model": "hand-written draft",
                              "provenance": "Typed in the multi-agent review module"}
                elif source == "recorded":
                    replay = {"raw": draft, "label": case["id"], "kind": "recorded", "model": case["model"],
                              "provenance": case["provenance"]}
                record = run_with_progress(lang, text=text, mode=mode, model=model, api_key=api_key,
                                           ui_scope=scope, previous=previous, replay=replay)
                st.session_state["review_latest"] = {"record": record, "s1": s1}
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    latest = st.session_state.get("review_latest")
    if latest:
        record = latest["record"]
        st.markdown(f"#### {T(lang, 'result')}")
        stage_strip(record, lang)
        st.caption(T(lang, "legend"))
        if latest.get("s1"):
            with st.container(border=True):
                st.markdown(f"**{T(lang, 's1_alone')}**")
                render_s1(latest["s1"], lang)
        render_s2(record, lang, key="review_opt", on_choice=_choose, expanded=True)


def render_bench_source(mode, model, api_key, lang):
    zh = lang == "zh"
    with st.container(border=True):
        chosen = st.selectbox(T(lang, "bench_case"), [c["id"] for c in CASES], key="review_bench_case",
                              format_func=lambda cid: next(c["id"] + " · " + c["title"] for c in CASES if c["id"] == cid))
        case = next(c for c in CASES if c["id"] == chosen)
        st.info(case["text"])
        st.caption(f"NT${case['budget']:,} · {case['days']} " + ("天" if zh else "days") + " · " + ", ".join(case["ids"]))
        st.write(T(lang, "bench_expected") + case["expected"])
        run = st.button(T(lang, "run"), type="primary", key="review_bench_run")
    if run:
        if mode != "live_llm":
            st.warning(T(lang, "bench_offline"))
        elif not (api_key and model):
            st.error(T(lang, "not_configured"))
        else:
            catalog, request = case_inputs(case)
            request["language"] = "繁體中文" if zh else "English"
            try:
                with st.spinner("…"):
                    st.session_state["review_bench_latest"] = run_experiment_system2(catalog, request, mode, model, api_key, case["id"])
            except (ValueError, OSError) as exc:
                st.error(str(exc))
    if st.session_state.get("review_bench_latest"):
        render_bench_system2(st.session_state["review_bench_latest"], lang)


def render_history(lang):
    zh = lang == "zh"
    i = 0 if zh else 1
    runs = list_runs()
    filters = T(lang, "filters")
    chosen = st.selectbox(T(lang, "history_source"), list(filters), format_func=lambda f: filters[f], key="review_history_source")
    keep = (lambda r: True) if chosen == "all" else (lambda r: r["source"] == chosen)
    chain = [r for r in runs if r.get("case_id") == "CHAIN_S2" and keep(r)]
    bench = [r for r in runs if r.get("flow_version") == BENCH_FLOW_VERSION and keep(r)]
    status = Counter(r["status"] for r in chain)
    codes = Counter(code for r in chain for code in finding_codes(r))
    row = st.columns(6)
    row[0].metric(T(lang, "m_total"), len(chain))
    row[1].metric(T(lang, "m_passed"), status["passed"])
    row[2].metric(T(lang, "m_corrected"), status["corrected"])
    row[3].metric(T(lang, "m_asked"), status["clarify"] + status["confirm"])
    row[4].metric(T(lang, "m_blocked"), status["blocked"])
    row[5].metric(T(lang, "m_overruled"), codes["AGENT_FINDING_OVERRULED"])
    bench_status = Counter(r.get("system2_status") for r in bench)
    row = st.columns(3)
    row[0].metric(T(lang, "b_passed"), bench_status["passed"])
    row[1].metric(T(lang, "b_corrected"), bench_status["corrected"])
    row[2].metric(T(lang, "b_blocked"), bench_status["blocked"])
    if not chain and not bench:
        st.info(T(lang, "none"))
        return
    if codes:
        st.markdown(f"**{T(lang, 'findings')}**")
        st.dataframe([{T(lang, "code"): code, T(lang, "meaning"): CODES.get(code, (code, code))[i], T(lang, "count"): count}
                      for code, count in codes.most_common()], hide_index=True, width="stretch")
    flagged = [r for r in chain if r.get("revisions") or r["status"] in ("corrected", "clarify", "confirm", "blocked")]
    if flagged:
        st.markdown(f"**{T(lang, 'corrections')}**")
        cols = T(lang, "cols")
        snapshot = chain_snapshot()
        st.dataframe([dict(zip(cols, (
            r["created_at"][:19].replace("T", " "), r["id"][:8], filters.get(r["source"], r["source"]),
            ORIGIN[origin(r)][i], r["request"]["text"],
            STATUS.get(r["status"], (r["status"],) * 2)[i].format(n=r.get("revisions", 0)),
            ", ".join(dict.fromkeys(finding_codes(r))),
            summarize(r.get("requirement_initial"), r.get("catalog") or snapshot, lang),
            summarize(r.get("requirement_final"), r.get("catalog") or snapshot, lang))))
            for r in flagged], hide_index=True, width="stretch")
    if chain:
        lookup = {r["id"]: r for r in chain}
        run_id = st.selectbox(T(lang, "detail"), list(lookup), key="review_history_record",
                              format_func=lambda rid: f"{lookup[rid]['created_at'][:19]} · {lookup[rid]['status']} · "
                                                      f"{lookup[rid]['request']['text'][:40]} · {rid[:8]}")
        stage_strip(lookup[run_id], lang)
        render_s2(lookup[run_id], lang)
    a, b = st.columns(2)
    a.download_button(T(lang, "export_md"), export_system2_markdown(chain + bench), file_name="VERIFICATION_LOG.md",
                      mime="text/markdown", key="review_export_md")
    b.download_button(T(lang, "export_json"), export_json(chain + bench, []), file_name="system2-review-log.json",
                      mime="application/json", key="review_export_json")
    st.caption(T(lang, "export_note"))


def render_review(mode, model, api_key, lang="zh"):
    st.subheader(T(lang, "title"))
    st.write(T(lang, "intro"))
    if mode == "offline_demo":
        st.caption(T(lang, "offline"))
    st.markdown(f"#### {T(lang, 'agents')}")
    render_agents(mode, model, lang)
    st.markdown(f"#### {T(lang, 'workbench')}")
    render_workbench(mode, model, api_key, lang)
    st.divider()
    st.markdown(f"#### {T(lang, 'history')}")
    render_history(lang)
