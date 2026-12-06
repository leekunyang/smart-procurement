"""Experiment orchestration.

System 1 (run_experiment): one answer, checked afterwards; the checker never edits it.
System 2 (run_experiment_system2): the same first answer, then validator feedback and at most one
revision by the model, validated again. Both answers are kept; nothing is overwritten.
"""
import json
from time import perf_counter

from core import audit_response, offline_response, reference_plan
from llm import PROMPT_VERSION, SYSTEM_PROMPT, build_input, call_model
from storage import save_run

BENCH_FLOW_VERSION = "system2-bench-v1"
REVISION_PROMPT = SYSTEM_PROMPT + """
System 2 revision round. An independent deterministic validator (the same check as the MCP tool
validate_purchase_plan) compared your previous answer with the source data and found the errors in
request.review.errors. request.review.source_facts comes from the MCP calculation tool
calculate_restock_plan: the quantity each product needs, the quotes that meet the deadline, and
products that have no eligible quote. Return a corrected JSON plan in the same schema. Fix every
listed error, keep within the budget, never invent a quote, and list every unmet product ID.
"""


def run_experiment(catalog, request, mode, model="", api_key="", case_id="CUSTOM"):
    if mode not in ("offline_demo", "live_llm"):
        raise ValueError("Unknown run mode")
    if mode == "live_llm":
        result = call_model(api_key, model, catalog, request)
        source = "api_error" if result["metadata"]["response_status"] == "api_error" else "live_llm"
    else:
        start = perf_counter()
        result = {"raw_response": offline_response(catalog, request),
                  "metadata": {"requested_model": "offline-rules", "returned_model": "offline-rules",
                               "response_status": "offline_demo", "error": None, "parameters": {}},
                  "latency_seconds": round(perf_counter() - start, 3)}
        source = "offline_demo"
    audit = audit_response(result["raw_response"], catalog, request) if source != "api_error" else None
    return save_run({**result, "source": source, "case_id": case_id, "request": request,
                     "catalog": catalog, "prompt_version": PROMPT_VERSION,
                     "system_prompt": SYSTEM_PROMPT if mode == "live_llm" else None,
                     "prompt_input": build_input(catalog, request) if mode == "live_llm" else None,
                     "audit": audit})


def source_facts(catalog, request):
    """Deterministic facts for the revision: needs, eligible quotes and missing quotes."""
    ref = reference_plan(catalog, request)
    eligible = {pid: [{k: q[k] for k in ("supplier_id", "unit_price", "lead_days", "moq")} for q in catalog["quotes"]
                      if q["product_id"] == pid and q["lead_days"] <= request["deadline_days"]]
                for pid in request["product_ids"]}
    return {"required_quantity": ref["needs"], "eligible_quotes": eligible,
            "products_without_eligible_quote_or_unknown": ref["unavailable_products"],
            "minimum_full_cost": ref["minimum_full_cost"], "full_replenishment_within_budget": ref["full_feasible"]}


def run_experiment_system2(catalog, request, mode, model="", api_key="", case_id="CUSTOM"):
    """Answer, validate, and when validation fails send the errors back for one revision."""
    if mode != "live_llm":
        raise ValueError("System 2 測試台需要真實模型；離線規則答案不需修正。")
    started = perf_counter()
    attempts = []
    first = call_model(api_key, model, catalog, request)
    if first["metadata"]["response_status"] == "api_error":
        return save_run({**first, "source": "api_error", "case_id": case_id, "request": request, "catalog": catalog,
                         "prompt_version": PROMPT_VERSION, "flow_version": BENCH_FLOW_VERSION, "audit": None,
                         "attempts": [], "system2_status": "api_error"})
    audit = audit_response(first["raw_response"], catalog, request)
    attempts.append({"attempt": 0, "role": "planner", "raw_response": first["raw_response"], "audit": audit,
                     "metadata": first["metadata"], "latency_seconds": first["latency_seconds"]})
    status = "passed" if audit["status"] == "checks_passed" else None
    if status is None:
        review = {"errors": audit["errors"], "source_facts": source_facts(catalog, request)}
        attempts.append({"attempt": 0, "role": "validator", "tool": "validate_purchase_plan + calculate_restock_plan",
                         "review": review})
        revised = call_model(api_key, model, catalog, {**request, "review": review,
                                                       "previous_answer": first["raw_response"]},
                             instructions=REVISION_PROMPT)
        if revised["metadata"]["response_status"] == "api_error":
            status = "api_error"
        else:
            audit2 = audit_response(revised["raw_response"], catalog, request)
            attempts.append({"attempt": 1, "role": "planner", "raw_response": revised["raw_response"], "audit": audit2,
                             "metadata": revised["metadata"], "latency_seconds": revised["latency_seconds"]})
            status = "corrected" if audit2["status"] == "checks_passed" else "blocked"
    final = next((a for a in reversed(attempts) if a["role"] == "planner"), attempts[0])
    return save_run({**first, "source": "live_llm", "case_id": case_id, "request": request, "catalog": catalog,
                     "prompt_version": PROMPT_VERSION, "flow_version": BENCH_FLOW_VERSION,
                     "system_prompt": SYSTEM_PROMPT, "revision_prompt": REVISION_PROMPT,
                     "prompt_input": build_input(catalog, request),
                     "audit": audit, "attempts": attempts, "system2_status": status,
                     "final_raw_response": final["raw_response"], "final_audit": final["audit"],
                     "latency_seconds": round(perf_counter() - started, 3),
                     "validator_note": "audit_response is the same check the MCP tool validate_purchase_plan runs; "
                                       "it runs on the exact snapshot given to the model (including T10's injected note)."})


def bench_summary(record):
    """One-line before/after text for logs."""
    first = record["attempts"][0]["audit"]["status"] if record.get("attempts") else None
    last = record.get("final_audit", {}).get("status") if record.get("final_audit") else None
    return json.dumps({"status": record.get("system2_status"), "first": first, "final": last}, ensure_ascii=False)
