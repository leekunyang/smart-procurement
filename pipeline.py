"""System 2 flow controller for the chain assistant.

request → planning agent → scope review (MCP rules + review agent) → revise once or ask the user
→ MCP tool → independent result verification → deterministic answer. Every step is recorded and
the planner's first draft is kept next to the corrected one; nothing is overwritten.
"""
from __future__ import annotations

from time import perf_counter

import agents
from answers import HELP, compose
from entities import ground
from mcp_client import MCPConnectionError, MCPSession, MCPToolError
from requirement import CONDITION_FIELDS, Requirement, canonical, changed_fields
from review_rules import expectations, format_value
from storage import save_run

FLOW_VERSION = "system2-v1"
MAX_REVISIONS = 1
STAGES = {
    "snapshot": ("讀取固定資料快照", "Pinning the data snapshot"),
    "plan": ("需求規劃 Agent 解析需求", "Planning agent reads the request"),
    "review": ("範圍審核：規則檢查 + 審核 Agent", "Scope review: rules + review agent"),
    "revise": ("退回規劃 Agent 修正", "Sent back to the planning agent"),
    "execute": ("MCP 工具查詢與計算", "MCP tool query and calculation"),
    "verify": ("結果驗證：重算報價、金額與限制", "Result check: recompute quotes, totals and limits"),
}
ERRORS = {
    "connection_error": ("MCP 服務無法連線或逾時；沒有使用任何本機替代資料。請重新整理後再試，或執行 mcp_client.py 檢查。",
                         "The MCP server could not be reached or timed out; no local fallback data was used."),
    "tool_error": ("MCP 工具拒絕了這個請求：{detail}", "The MCP tool rejected the request: {detail}"),
    "data_version_mismatch": ("資料在處理期間更新，規劃與審核使用的版本不同，已停止。請重新送出。",
                              "The data changed while processing, so planning and review would use different versions. Please resend."),
    "api_error": ("模型服務呼叫失敗（{detail}）。這是 API 問題，不是模型幻覺。", "The model API call failed ({detail}). This is an API problem, not a hallucination."),
    "model_format": ("規劃 Agent 兩次都沒有產生可執行的結構化需求，已停止，不會猜測。請換個說法。",
                     "The planning agent produced no valid structured requirement twice; stopping instead of guessing."),
    "verification_failed": ("結果驗證未通過，已攔截此結果，不顯示為建議。", "The result failed verification and was blocked."),
}


class PipelineError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


def tool_for(req):
    if req["action"] == "summary":
        return "get_chain_summary", {"branch_ids": req["branch_ids"]}
    if req["action"] in ("inventory", "low_stock"):
        return "get_branch_inventory", {"branch_ids": req["branch_ids"], "product_ids": req["product_ids"],
                                        "low_stock_only": req["action"] == "low_stock"}
    if req["action"] == "quotes":
        return "compare_supplier_quotes", {"product_ids": req["product_ids"], "deadline_days": req["deadline_days"]}
    return "plan_chain_restock", {k: req[k] for k in ("branch_ids", "product_ids", "budget", "deadline_days",
                                                      "fill_target", "allow_transfers")}


def offline_plan(text, previous, ui_scope, data):
    """Rule-based stand-in for the planning agent (offline demo only, not AI evidence)."""
    g = ground(text, data)
    exp, followup, conflict = expectations(g, previous, ui_scope, data)
    actions = g["actions"]
    strong_restock = any(w in g["text"] for w in ("補滿", "補足", "補齊", "調貨", "採購", "規劃", "方案", "幫",
                                                   "top up", "plan", "transfer", "purchase"))
    if "action" in exp:
        action = exp["action"][0]
    elif "restock" in actions and strong_restock:
        action = "restock"
    else:
        action = next((a for a in ("low_stock", "quotes", "inventory", "summary", "restock") if a in actions), None)
    if not action:
        return {"mode": "help", "requirement": None, "evidence": {}, "question": None}
    req = {field: value for field, (value, _basis) in exp.items() if field != "action"}
    if conflict:
        req["branch_ids"] = conflict["text"]
    return {"mode": "update" if followup else "new", "requirement": Requirement.model_validate({**req, "action": action}).model_dump(),
            "evidence": {}, "question": None}


def replay_plan(raw):
    """Recorded System 1 output (router-v1 or planner schema) replayed through System 2."""
    parsed = agents.extract_json(raw)
    if "mode" in parsed:
        return agents.parse_planner(raw)
    if parsed.get("action") == "help":
        return {"mode": "help", "requirement": None, "evidence": {}, "question": None}
    return {"mode": "new", "requirement": Requirement.model_validate(agents.fill_defaults(parsed)).model_dump(),
            "evidence": {}, "question": None}


def _agent_issues(review, rules):
    """Reviewer-agent findings, overruled where deterministic checks already settle the field.

    A field is settled when the rules confirmed it from the words, the previous requirement or the
    on-screen scope, when the tool does not use it, or when an unspecified condition keeps its default.
    Product and branch defaults stay open: the agent may catch a paraphrase the rules do not know.
    """
    settled = {}
    for c in rules["checks"]:
        if c["status"] == "not_applicable":
            settled[c["field"]] = "field not used by this action"
        elif c["status"] == "ok" and c.get("basis") in ("explicit", "ui_scope", "inherited"):
            settled[c["field"]] = f"confirmed from {c['basis']}"
        elif c["status"] == "ok" and c.get("basis") == "default" and c["field"] in CONDITION_FIELDS:
            settled[c["field"]] = "unspecified condition keeps its default"
    active, overruled = [], []
    for item in review["issues"]:
        entry = {"code": "AGENT_FINDING", "severity": "clarify" if review["verdict"] == "clarify" else "revise",
                 "field": item["field"], "message_zh": item["problem"], "message_en": item["problem"],
                 "expected": item.get("expected"), "source": "agent"}
        if item["field"] in settled:
            overruled.append({**entry, "overruled_because": settled[item["field"]]})
        else:
            active.append(entry)
    if review["verdict"] == "clarify" and review.get("question") and not review["issues"]:
        active.append({"code": "AGENT_QUESTION", "severity": "clarify", "field": "other",
                       "message_zh": review["question"], "message_en": review["question"], "source": "agent"})
    return active, overruled


def _feedback(issues):
    return [{"field": i["field"], "problem": i["message_en"], **({"expected": i["expected"]} if "expected" in i else {})}
            for i in issues]


# Where the first draft came from when the planning agent did not write it in this run.
DRAFT_KINDS = ("recorded", "system1_live", "manual")


def _draft_source(replay, mode):
    """recorded → replay (old output); manual → manual_draft (typed by a person); system1_live → this run's mode."""
    if not replay:
        return mode
    kind = replay.get("kind", "recorded")
    if kind not in DRAFT_KINDS:
        raise ValueError("Unknown draft kind")
    return {"recorded": "replay", "manual": "manual_draft", "system1_live": mode}[kind]


def run_system2(text, mode, model="", api_key="", ui_scope=None, previous=None, history=None,
                choice=None, replay=None, progress=None):
    """Run one chain request through System 2 and save the full record.

    replay = {"raw", "label", "model", "provenance", "kind"} reviews a draft the planner did not write:
    a recorded System 1 error, a live System 1 output, or a hand-written proposal. Review, revision,
    execution and verification are the same as for the planner's own draft.
    """
    text = (text or "").strip()
    if not text:
        raise ValueError("請先輸入連鎖營運問題。")
    if mode not in ("live_llm", "offline_demo"):
        raise ValueError("Unknown run mode")
    progress = progress or (lambda stage, state="running": None)
    history = history or []
    started = perf_counter()
    steps = []
    record = {
        "case_id": "CHAIN_S2", "flow_version": FLOW_VERSION, "mode": mode,
        "source": "user_confirmed" if choice else _draft_source(replay, mode),
        "request": {"text": text, "ui_branch_scope": ui_scope, "previous_requirement": previous,
                    "history": history[-4:], "choice": choice, "replay": replay},
        "requirement_before": previous, "requirement_initial": None, "requirement_final": None,
        "revisions": 0, "status": None, "steps": steps, "tool": None, "arguments": None, "tool_result": None,
        "verification": None, "answer": None, "clarification": None, "error": None, "changed_fields": [],
        "agents": {"planner": {"model": agents.agent_model("planner", model) if mode == "live_llm" else "offline-rules",
                               "prompt_version": agents.PLANNER_VERSION},
                   "reviewer": {"model": agents.agent_model("reviewer", model) if mode == "live_llm" else None,
                                "prompt_version": agents.REVIEWER_VERSION}},
        "raw_response": "", "metadata": {"response_status": "not_called", "requested_model": None, "returned_model": None, "error": None},
        "catalog": {}, "mcp_trace": [],
    }
    try:
        with MCPSession() as mcp:
            progress("snapshot")
            snapshot, _ = mcp.call("get_chain_catalog")
            sha = snapshot["data_sha256"]
            record.update(catalog=snapshot, data_sha256=sha)
            if choice:
                final = canonical(choice["requirement"], snapshot)
                steps.append({"stage": "user_choice", "agent": "user", "status": "ok",
                              "option_id": choice.get("option_id"), "requirement": final})
                record["requirement_initial"] = final
                status = "confirmed"
            else:
                final, status = _plan_and_review(text, mode, model, api_key, ui_scope, previous, history,
                                                 replay, snapshot, sha, mcp, steps, record, progress)
            if final is not None:
                _execute(final, status, snapshot, sha, mcp, steps, record, progress)
            record["mcp_trace"] = mcp.traces
    except MCPConnectionError:
        _fail(record, "connection_error")
    except MCPToolError as exc:
        _fail(record, "data_version_mismatch" if "DATA_VERSION_MISMATCH" in str(exc) else "tool_error", str(exc)[-200:])
    except PipelineError as exc:
        _fail(record, exc.code, exc.detail)
    if record["requirement_final"]:
        record["changed_fields"] = changed_fields(previous, record["requirement_final"])
    record["latency_seconds"] = round(perf_counter() - started, 3)
    progress("done", "complete")
    return save_run(record)


def _fail(record, code, detail=""):
    zh, en = ERRORS[code]
    record.update(status="error", error={"code": code, "message_zh": zh.format(detail=detail), "message_en": en.format(detail=detail)})
    if code == "api_error":
        record["source"] = "api_error"


def _plan(text, mode, model, api_key, ui_scope, previous, history, replay, snapshot, steps, record,
          attempt, feedback=None, draft=None):
    """One planning step: live agent, offline rules or a replayed recorded output."""
    if replay and attempt == 0:
        step = {"stage": "plan", "agent": "planner", "attempt": 0, "replayed": True, "label": replay.get("label"),
                "draft_kind": replay.get("kind", "recorded"),
                "raw_output": replay["raw"], "model": replay.get("model", "recorded System 1 output")}
        try:
            step.update(parsed=replay_plan(replay["raw"]), status="ok")
        except (ValueError, TypeError) as exc:
            step.update(parsed=None, status="format_error", parse_error=str(exc)[:300])
        record.update(raw_response=replay["raw"], metadata={"response_status": "replayed" if step["draft_kind"] == "recorded"
                                                            else step["draft_kind"], "error": None,
                                                            "requested_model": step["model"], "returned_model": step["model"]})
    elif mode == "live_llm":
        step = agents.run_planner(api_key, model, snapshot, text, previous, ui_scope, history, feedback, draft)
        step.update(stage="plan" if attempt == 0 else "revise", attempt=attempt)
        if step["status"] == "api_error":
            steps.append(step)
            raise PipelineError("api_error", step["metadata"]["error"]["message"])
        if attempt == 0:
            record.update(raw_response=step["raw_output"], metadata=step["metadata"])
    else:
        parsed = offline_plan(text, previous, ui_scope, snapshot)
        if feedback:
            # Offline correction applies the reviewer's grounded values (rule-based, not an AI repair).
            suggestion = feedback[0].get("_suggestion")
            if suggestion:
                parsed = {**parsed, "mode": parsed["mode"], "requirement": suggestion}
        step = {"stage": "plan" if attempt == 0 else "revise", "agent": "planner", "attempt": attempt,
                "model": "offline-rules", "status": "ok", "parsed": parsed, "raw_output": None}
    steps.append(step)
    return step


def _review(text, mode, model, api_key, ui_scope, previous, snapshot, sha, mcp, steps, plan_step, attempt):
    parsed = plan_step.get("parsed")
    proposal = parsed["requirement"] if parsed else None
    planner_mode = parsed["mode"] if parsed else "format_error"
    rules, trace = mcp.call("check_request_scope", {"text": text, "proposal": proposal, "previous": previous,
                                                    "ui_branch_scope": ui_scope, "planner_mode": planner_mode,
                                                    "expected_data_sha256": sha})
    issues = list(rules["issues"])
    if plan_step["status"] != "ok":
        issues.append({"code": "MODEL_FORMAT", "severity": "revise", "field": "format", "source": "rules",
                       "message_zh": f"規劃 Agent 的輸出不是有效的結構化需求：{plan_step.get('parse_error')}",
                       "message_en": f"The planner output is not a valid structured requirement: {plan_step.get('parse_error')}"})
    # An unreadable draft is recorded on the rules step too, so the record shows why it was sent back.
    verdict = rules["verdict"] if plan_step["status"] == "ok" or rules["verdict"] == "clarify" else "revise"
    steps.append({"stage": "review", "agent": "rules", "tool": "check_request_scope", "attempt": attempt,
                  "verdict": verdict, "issues": issues, "checks": rules["checks"],
                  "expected": rules["expected"], "suggestion": rules["suggestion"], "followup": rules["followup"],
                  "latency_seconds": trace["latency_seconds"]})
    agent_active = []
    if mode == "live_llm" and proposal is not None and rules["verdict"] != "clarify":
        review_step = agents.run_reviewer(api_key, model, snapshot, text, previous, ui_scope, proposal, planner_mode)
        review_step.update(stage="review", attempt=attempt)
        if review_step["status"] == "ok":
            agent_active, overruled = _agent_issues(review_step["parsed"], rules)
            review_step.update(active_issues=agent_active, overruled_issues=overruled,
                               verdict=review_step["parsed"]["verdict"])
        steps.append(review_step)
    return rules, issues + agent_active, proposal, parsed


def _plan_and_review(text, mode, model, api_key, ui_scope, previous, history, replay, snapshot, sha, mcp,
                     steps, record, progress):
    feedback = draft = None
    for attempt in range(MAX_REVISIONS + 1):
        progress("plan" if attempt == 0 else "revise")
        plan_step = _plan(text, mode, model, api_key, ui_scope, previous, history, replay, snapshot, steps,
                          record, attempt, feedback, draft)
        parsed = plan_step.get("parsed")
        if attempt == 0:
            record["requirement_initial"] = parsed["requirement"] if parsed else None
        progress("review")
        rules, issues, proposal, parsed = _review(text, mode, model, api_key, ui_scope, previous, snapshot, sha,
                                                  mcp, steps, plan_step, attempt)
        clarify = [i for i in issues if i["severity"] == "clarify"]
        revise = [i for i in issues if i["severity"] == "revise"]
        if clarify:
            record["clarification"] = _clarification("clarify", clarify, rules, proposal, parsed, snapshot)
            record["status"] = "clarify"
            return None, "clarify"
        if not revise:
            if proposal is None:
                if parsed and parsed["mode"] == "clarify":
                    record["clarification"] = {"kind": "clarify", "message_zh": parsed.get("question") or "請再具體描述需求。",
                                               "message_en": parsed.get("question") or "Please describe the request more specifically.",
                                               "issues": [], "options": []}
                    record["status"] = "clarify"
                    return None, "clarify"
                record.update(status="help", answer={"zh": HELP["zh"], "en": HELP["en"], "rows": []})
                return None, "help"
            final = canonical(proposal, snapshot)
            return final, "passed" if attempt == 0 else "corrected"
        if attempt < MAX_REVISIONS:
            record["revisions"] += 1
            feedback = _feedback(revise)
            if mode == "offline_demo":
                # Offline has no model: the correction applies the grounded values and is labelled as rules.
                feedback = [{**feedback[0], "_suggestion": rules["suggestion"]}] + feedback[1:]
            draft = parsed
            continue
        if all(i["code"] == "MODEL_FORMAT" for i in revise):
            raise PipelineError("model_format")
        hard = [i for i in revise if i["source"] == "rules" and i["code"] != "UNSUPPORTED_VALUE"]
        kind = "blocked" if hard else "confirm"
        record["clarification"] = _clarification(kind, revise, rules, proposal, parsed, snapshot)
        record["status"] = kind
        return None, kind
    raise AssertionError("unreachable")


def _summary(req, data, lang):
    keys = ("action", "branch_ids", "product_ids") + (("budget", "deadline_days", "fill_target", "allow_transfers")
                                                      if req["action"] == "restock" else ())
    return ("；" if lang == "zh" else "; ").join(format_value(k, req[k], data, lang) for k in keys)


def _clarification(kind, issues, rules, proposal, parsed, data):
    options = next((i["options"] for i in issues if i.get("options")), [])
    suggestion = rules.get("suggestion")
    if kind == "confirm" and proposal:
        options = [{"id": "confirm", "label_zh": "確認依規劃 Agent 的理解執行：" + _summary(canonical(proposal, data), data, "zh"),
                    "label_en": "Run the planner's reading: " + _summary(canonical(proposal, data), data, "en"),
                    "requirement": canonical(proposal, data)}]
        if suggestion and canonical(suggestion, data) != canonical(proposal, data):
            options.append({"id": "suggested", "label_zh": "改用審核依原文得出的條件：" + _summary(suggestion, data, "zh"),
                            "label_en": "Use the reviewer's reading: " + _summary(suggestion, data, "en"),
                            "requirement": suggestion})
    if kind == "blocked" and suggestion:
        options = [{"id": "suggested", "label_zh": "使用審核建議的條件執行：" + _summary(suggestion, data, "zh"),
                    "label_en": "Run with the reviewer's corrected conditions: " + _summary(suggestion, data, "en"),
                    "requirement": suggestion}]
    head = {"clarify": ("需要你確認：", "Please confirm:"),
            "confirm": ("審核仍有疑慮，執行前請確認：", "The review still has doubts; please confirm before running:"),
            "blocked": ("修正一次後仍未通過審核，已攔截，未執行任何查詢：", "Still failing review after one correction, so nothing was run:")}[kind]
    if parsed and parsed.get("question") and kind == "clarify" and not any(i["source"] == "rules" for i in issues):
        head = (parsed["question"], parsed["question"])
    return {"kind": kind, "message_zh": head[0] + "\n" + "\n".join("• " + i["message_zh"] for i in issues),
            "message_en": head[1] + "\n" + "\n".join("• " + i["message_en"] for i in issues),
            "issues": issues, "options": options}


def _execute(final, status, snapshot, sha, mcp, steps, record, progress):
    tool, args = tool_for(final)
    progress("execute")
    result, trace = mcp.call(tool, {**args, "expected_data_sha256": sha})
    steps.append({"stage": "execute", "agent": "mcp", "tool": tool, "arguments": args, "status": "ok",
                  "latency_seconds": trace["latency_seconds"]})
    progress("verify")
    verification, trace = mcp.call("verify_chain_result", {"tool": tool, "arguments": args, "result": result,
                                                           "expected_data_sha256": sha})
    steps.append({"stage": "verify", "agent": "rules", "tool": "verify_chain_result", "verdict": verification["verdict"],
                  "checks": verification["checks"], "latency_seconds": trace["latency_seconds"]})
    record.update(tool=tool, arguments=args, tool_result=result, verification=verification, requirement_final=final)
    if verification["verdict"] != "pass":
        zh, en = ERRORS["verification_failed"]
        record.update(status="blocked", clarification={
            "kind": "blocked", "options": [], "issues": verification["failed"],
            "message_zh": zh + "\n" + "\n".join("• " + c["label_zh"] + "：" + c["detail_zh"] for c in verification["failed"]),
            "message_en": en + "\n" + "\n".join("• " + c["label_en"] + ": " + c["detail_en"] for c in verification["failed"])})
        return
    record.update(status=status, answer=compose(tool, result, final, snapshot))
