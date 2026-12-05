"""Experiment orchestration. A generated answer is never corrected by the checker."""
from time import perf_counter

from core import audit_response, offline_response
from llm import PROMPT_VERSION, SYSTEM_PROMPT, build_input, call_model
from storage import save_run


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
