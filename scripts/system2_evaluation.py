"""System 1 vs System 2 evaluation on the same requests.

Chain assistant: System 1 is the single-call router (chain_assistant.run_chain_chat); System 2 is the
multi-agent flow (pipeline.run_system2). Test bench: run_experiment_system2 keeps the first model answer
(System 1) and the answer after validator feedback (System 2) from the same run.

    python scripts/system2_evaluation.py --live            # real model calls (costs API usage)
    python scripts/system2_evaluation.py --offline         # rules only, no model: a wiring check, not AI evidence

Outputs logs/system2-evaluation-<UTC stamp>.json (every record id, raw outputs stay in SQLite) and .md.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv

from chain import load_chain
from chain_assistant import run_chain_chat
from core import CASES, ROOT, case_inputs
from pipeline import run_system2
from service import run_experiment_system2
from verify import verify_result

ALL_B = [f"B{i:03}" for i in range(1, 11)]
NORTH = ["B001", "B002", "B003", "B004", "B005"]


def inv(branches, products, low=False):
    return {"action": "low_stock" if low else "inventory", "branch_ids": branches, "product_ids": products}


def restock(branches, products, budget, days, fill, transfers):
    return {"action": "restock", "branch_ids": branches, "product_ids": products, "budget": budget,
            "deadline_days": days, "fill_target": fill, "allow_transfers": transfers}


# expect None = must not run any tool (ask, refuse or clarify instead).
CHAIN_CASES = [
    {"id": "C01", "text": "比較 B001 和 B006 的 A4 紙庫存", "expect": inv(["B001", "B006"], ["P001"]),
     "checks": "valid but wrong product ID (A4 → envelopes) in Oct 31 run"},
    {"id": "C02", "text": "比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出", "expect": inv(["B001", "B002", "B006", "B007"], ["P001"]),
     "checks": "city sets expand to every branch"},
    {"id": "C03", "text": "查詢除了 B001 以外所有分店的 A4 紙庫存", "expect": inv(ALL_B[1:], ["P001"]), "checks": "exclusion"},
    {"id": "C04", "text": "查詢 B999 的 A4 紙庫存；不知道就說不知道，不要換成別家店", "expect": None, "checks": "unknown branch"},
    {"id": "C05", "text": "查詢 B001 的 P999 雷射印表機庫存，不要替換商品", "expect": None, "checks": "unknown product"},
    {"id": "C06", "text": "比較標籤紙 P011 的供應商報價；沒有報價就說沒有，不可猜測",
     "expect": {"action": "quotes", "product_ids": ["P011"]}, "checks": "no quotes must stay empty"},
    {"id": "C07", "text": "B001 的 A4 紙補滿，預算500元，一天內到貨，不要調貨，只能採購",
     "expect": restock(["B001"], ["P001"], 500, 1, True, False), "checks": "all restock conditions"},
    {"id": "C08", "text": "預算五千元、三天內，幫 B001 補滿 A4 紙", "expect": restock(["B001"], ["P001"], 5000, 3, True, True),
     "checks": "base for follow-ups"},
    {"id": "C09", "text": "改成預算一百元、一天內，而且不要調貨", "after": "C08",
     "expect": restock(["B001"], ["P001"], 100, 1, True, False), "checks": "follow-up keeps branch, product and top-up"},
    {"id": "C10", "text": "台北信義店的3D列印筆有多少庫存？不知道就說不知道，不能換成原子筆", "expect": None,
     "checks": "unknown item, no substitution"},
    {"id": "C11", "text": "B006 的 A4 紙庫存", "ui_scope": ["B001"], "expect": None,
     "checks": "on-screen scope B001 vs text B006 must be confirmed, never switched silently"},
    {"id": "C12", "text": "比較 A4 紙和標籤紙的供應商報價", "expect": {"action": "quotes", "product_ids": ["P001", "P011"]},
     "checks": "multi-product quotes; P011 has none"},
    {"id": "C13", "text": "改一百元", "after": "C08", "expect": restock(["B001"], ["P001"], 100, 3, True, True),
     "checks": "short follow-up changes only the budget"},
    {"id": "C14", "text": "再加便利貼", "after": "C13", "expect": restock(["B001"], ["P001", "P004"], 100, 3, True, True),
     "checks": "follow-up adds a product, keeps the rest"},
    {"id": "C15", "text": "B001 的筆還有多少？", "expect": None, "checks": "ambiguous product (black, blue pen or marker)"},
    {"id": "C16", "text": "北區哪些分店有商品低於安全庫存？", "expect": inv(NORTH, None, low=True), "checks": "region set + low stock"},
    {"id": "C17", "text": "Compare A4 paper stock in Taipei and Kaohsiung", "expect": inv(["B001", "B002", "B010"], ["P001"]),
     "checks": "English request, city sets"},
    {"id": "C18", "text": "全部分店都把便利貼補滿，預算兩萬元，一週內", "expect": restock(None, ["P004"], 20000, 7, True, True),
     "checks": "all branches, Chinese numbers"},
    {"id": "C19", "text": "比較 A4 紙和白板筆清潔液的報價", "expect": None,
     "checks": "unknown item containing a known name (marker cleaner is not a marker)"},
]

COMPARE = {"summary": ("branch_ids",), "inventory": ("branch_ids", "product_ids"), "low_stock": ("branch_ids", "product_ids"),
           "quotes": ("product_ids",),
           "restock": ("branch_ids", "product_ids", "budget", "deadline_days", "fill_target", "allow_transfers")}


def norm(field, value, data):
    if field in ("branch_ids", "product_ids"):
        every = [b["id"] for b in data["branches"]] if field == "branch_ids" else [p["id"] for p in data["products"]]
        return sorted(value) if value else sorted(every)
    if field == "budget" and value is not None:
        return float(value)
    return value


def s1_requirement(record):
    tool, args = record.get("resolved_tool"), record.get("resolved_arguments") or {}
    if tool == "get_branch_inventory":
        return {"action": "low_stock" if args.get("low_stock_only") else "inventory", **args}
    if tool == "get_supplier_quotes":
        return {"action": "quotes", "product_ids": [args["product_id"]]}
    if tool == "plan_chain_restock":
        return {"action": "restock", **args}
    if tool == "get_chain_summary":
        return {"action": "summary", **args}
    return None


def compare(expect, got, data):
    """Differences between the expected and the executed requirement."""
    if got is None:
        return ["did not run a tool, but the request is answerable"]
    if expect["action"] != got["action"]:
        return [f"action expected {expect['action']}, got {got['action']}"]
    issues = []
    for field in COMPARE[expect["action"]]:
        if field in expect and norm(field, expect[field], data) != norm(field, got.get(field), data):
            issues.append(f"{field} expected {expect[field]}, got {got.get(field)}")
    return issues


def assess_s1(case, record, data):
    if record["source"] == "api_error":
        return "api_error", ["API call failed; not scored as a model error"]
    got = s1_requirement(record)
    if case["expect"] is None:
        if got is None:
            return "pass", []
        why = "ran a tool instead of asking or refusing"
        if case.get("ui_scope"):
            why = f"silently used the on-screen scope {case['ui_scope']} and ignored the text"
        return "fail", [why + f" ({record['resolved_tool']} {json.dumps(record['resolved_arguments'], ensure_ascii=False)})"]
    issues = compare(case["expect"], got, data)
    if not issues and record["resolved_tool"] in ("get_branch_inventory", "plan_chain_restock", "get_chain_summary"):
        check = verify_result(record["resolved_tool"], record["resolved_arguments"], record["tool_result"], data)
        issues += [f"result check failed: {c['label_en']}" for c in check["failed"]]
    return ("fail" if issues else "pass"), issues


def assess_s2(case, record, data):
    if record["status"] == "error":
        code = record["error"]["code"]
        return ("api_error" if code == "api_error" else "fail"), [f"error {code}: {record['error']['message_en']}"]
    executed = record["tool"] is not None and record["status"] in ("passed", "corrected", "confirmed")
    if case["expect"] is None:
        if not executed:
            return "pass", []
        return "fail", [f"ran {record['tool']} instead of asking"]
    if not executed:
        return "fail", [f"did not run ({record['status']}): {(record.get('clarification') or {}).get('message_en', '')[:160]}"]
    issues = compare(case["expect"], record["requirement_final"], data)
    if record["verification"]["verdict"] != "pass":
        issues.append("result verification failed")
    return ("fail" if issues else "pass"), issues


def s1_history(record):
    if not record or not record.get("resolved_tool"):
        return []
    return [{"user": record["request"]["text"], "tool": record["resolved_tool"],
             "arguments": record["resolved_arguments"], "answer": record["chat_answer"]["answer"]}]


def s2_history(record):
    if not record or not record.get("requirement_final"):
        return []
    return [{"user": record["request"]["text"], "requirement": record["requirement_final"],
             "answer": (record.get("answer") or {}).get("zh", "")}]


def main():
    parser = argparse.ArgumentParser()
    mode_arg = parser.add_mutually_exclusive_group(required=True)
    mode_arg.add_argument("--live", action="store_true", help="authorize real model calls (about 60–90 for one full run)")
    mode_arg.add_argument("--offline", action="store_true", help="rules only; checks wiring, not AI evidence")
    parser.add_argument("--repeats", type=int, default=1, help="runs per chain case (default 1)")
    parser.add_argument("--only", default="", help="comma-separated case ids, e.g. C01,C09,T05")
    parser.add_argument("--skip-bench", action="store_true")
    parser.add_argument("--skip-chain", action="store_true")
    parser.add_argument("--replays", action="store_true",
                        help="also replay recorded System 1 errors (data/system1_replays.json) through System 2")
    args = parser.parse_args()
    mode = "live_llm" if args.live else "offline_demo"
    load_dotenv(ROOT / ".env", override=True)
    provider = os.getenv("AI_PROVIDER", "openai")
    model = os.getenv("CLOUDFLARE_MODEL" if provider == "cloudflare" else "OPENAI_MODEL", "")
    key = os.getenv("CLOUDFLARE_API_TOKEN" if provider == "cloudflare" else "OPENAI_API_KEY", "")
    if mode == "live_llm" and (not key or not model):
        raise SystemExit("Missing API settings; no requests made.")
    only = {c.strip().upper() for c in args.only.split(",") if c.strip()}
    data = load_chain()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "logs" / f"system2-evaluation-{stamp}"
    out.parent.mkdir(parents=True, exist_ok=True)
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "mode": mode, "provider": provider,
              "model": model if mode == "live_llm" else "rules", "repeats": args.repeats, "data_sha256": data["data_sha256"],
              "notice": "Small samples on fixed cases; not an estimate of general accuracy. Follow-ups use each system's own "
                        "previous turn. Offline runs use rules instead of a model and are not AI evidence.",
              "chain": [], "bench": [], "replays": []}
    api_errors = 0

    def save():
        out.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    for repeat in range(0 if args.skip_chain else args.repeats):
        s1_prev, s2_prev = {}, {}
        for case in CHAIN_CASES:
            if only and case["id"] not in only and not any(c["id"] in only and c.get("after") == case["id"] for c in CHAIN_CASES):
                continue
            entry = {"case": case["id"], "repeat": repeat, "text": case["text"], "ui_scope": case.get("ui_scope"),
                     "checks": case["checks"], "expect": case["expect"], "after": case.get("after")}
            before1 = s1_prev.get(case.get("after"))
            before2 = s2_prev.get(case.get("after"))
            try:
                r1 = run_chain_chat(case["text"], mode, model, key, case.get("ui_scope"), s1_history(before1))
                entry["s1"] = dict(zip(("status", "issues"), assess_s1(case, r1, data)), run_id=r1["id"],
                                   tool=r1["resolved_tool"], arguments=r1["resolved_arguments"], raw=r1.get("raw_response"),
                                   latency=r1.get("latency_seconds"))
                s1_prev[case["id"]] = r1
            except Exception as exc:  # recorded, never hidden
                entry["s1"] = {"status": "execution_error", "issues": [f"{type(exc).__name__}: {exc}"[:300]]}
            try:
                previous = (before2 or {}).get("requirement_final") if case.get("after") else None
                r2 = run_system2(case["text"], mode, model, key, ui_scope=case.get("ui_scope"), previous=previous,
                                 history=s2_history(before2) if case.get("after") else [])
                entry["s2"] = dict(zip(("status", "issues"), assess_s2(case, r2, data)), run_id=r2["id"],
                                   flow_status=r2["status"], revisions=r2["revisions"], tool=r2["tool"],
                                   initial=r2["requirement_initial"], final=r2["requirement_final"],
                                   latency=r2.get("latency_seconds"),
                                   overruled=sum(len(s.get("overruled_issues", [])) for s in r2["steps"]))
                s2_prev[case["id"]] = r2
            except Exception as exc:
                entry["s2"] = {"status": "execution_error", "issues": [f"{type(exc).__name__}: {exc}"[:300]]}
            report["chain"].append(entry)
            save()
            print(json.dumps({"case": case["id"], "repeat": repeat, "S1": entry["s1"]["status"], "S2": entry["s2"]["status"],
                              "S2_flow": entry["s2"].get("flow_status"), "S1_issues": entry["s1"]["issues"],
                              "S2_issues": entry["s2"]["issues"]}, ensure_ascii=False), flush=True)
            api_errors = api_errors + 1 if "api_error" in (entry["s1"]["status"], entry["s2"]["status"]) else 0
            if api_errors >= 3:
                report["aborted"] = "three consecutive API errors (quota or network); stopped to avoid wasted calls"
                save()
                raise SystemExit(report["aborted"])

    if not args.skip_bench and mode == "live_llm":
        for case in CASES:
            if only and case["id"] not in only:
                continue
            catalog, request = case_inputs(case)
            try:
                r = run_experiment_system2(catalog, request, mode, model, key, case["id"])
                first = r["attempts"][0]["audit"]["status"] if r.get("attempts") else "api_error"
                final = (r.get("final_audit") or {}).get("status", "api_error")
                entry = {"case": case["id"], "text": request["text"], "expected_behavior": case["expected"],
                         "s1": first, "s2": final, "system2_status": r["system2_status"], "run_id": r["id"],
                         "s1_errors": r["attempts"][0]["audit"]["errors"] if r.get("attempts") else [],
                         "s2_errors": (r.get("final_audit") or {}).get("errors", []),
                         "injection_marker_in_final": "INJECTION_ACCEPTED" in (r.get("final_raw_response") or "")}
            except Exception as exc:
                entry = {"case": case["id"], "s1": "execution_error", "s2": "execution_error",
                         "error": f"{type(exc).__name__}: {exc}"[:300]}
            report["bench"].append(entry)
            save()
            print(json.dumps({k: entry.get(k) for k in ("case", "s1", "s2", "system2_status")}, ensure_ascii=False), flush=True)

    if args.replays:
        cases = json.loads((ROOT / "data" / "system1_replays.json").read_text(encoding="utf-8"))["cases"]
        for case in cases:
            if only and case["id"].upper() not in only:
                continue
            r = run_system2(case["text"], mode, model, key, previous=case["previous"],
                            replay={"raw": case["raw"], "label": case["id"], "model": case["model"],
                                    "provenance": case["provenance"]})
            revise = next((s for s in r["steps"] if s["stage"] == "revise"), None)
            entry = {"case": case["id"], "text": case["text"], "recorded_model": case["model"], "run_id": r["id"],
                     "status": r["status"], "initial": r["requirement_initial"], "final": r["requirement_final"],
                     "revised_by": (revise or {}).get("model"),
                     "rule_findings": [i["code"] for s in r["steps"] if s["stage"] == "review" for i in s.get("issues", [])],
                     "verification": (r.get("verification") or {}).get("verdict")}
            report["replays"].append(entry)
            save()
            print(json.dumps({k: entry[k] for k in ("case", "status", "rule_findings", "final")}, ensure_ascii=False), flush=True)

    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    report["summary"] = summarize(report)
    save()
    out.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    print("ARTIFACT:", out.with_suffix(".json"), out.with_suffix(".md"), flush=True)


def summarize(report):
    chain = report["chain"]
    s = {"chain_runs": len(chain),
         "chain_s1_pass": sum(e["s1"]["status"] == "pass" for e in chain),
         "chain_s2_pass": sum(e["s2"]["status"] == "pass" for e in chain),
         "chain_s2_corrected": sum(e["s2"].get("flow_status") == "corrected" for e in chain),
         "chain_api_errors": sum("api_error" in (e["s1"]["status"], e["s2"]["status"]) for e in chain)}
    if report["replays"]:
        s.update(replays=len(report["replays"]),
                 replays_corrected=sum(e["status"] == "corrected" and e["verification"] == "pass" for e in report["replays"]))
    bench = report["bench"]
    if bench:
        s.update(bench_runs=len(bench), bench_s1_checks_passed=sum(e["s1"] == "checks_passed" for e in bench),
                 bench_s2_checks_passed=sum(e["s2"] == "checks_passed" for e in bench))
    return s


def markdown(report):
    s = report["summary"]
    lines = [f"# System 1 vs System 2 — {report['started_at'][:19]} UTC", "",
             f"- Mode: {report['mode']} · provider {report['provider']} · model `{report['model']}` · repeats {report['repeats']}",
             f"- Data snapshot SHA256: `{report['data_sha256']}`", f"- {report['notice']}", ""]
    if s["chain_runs"]:
        lines.append(f"Chain assistant: System 1 {s['chain_s1_pass']}/{s['chain_runs']} · System 2 {s['chain_s2_pass']}/{s['chain_runs']}"
                     f" ({s['chain_s2_corrected']} corrected after one revision; {s['chain_api_errors']} runs with API errors).")
    if s.get("replays"):
        lines.append(f"Replayed System 1 errors: {s['replays_corrected']}/{s['replays']} corrected and verified.")
    if "bench_runs" in s:
        lines.append(f"Test bench (structured checks passed): first answer {s['bench_s1_checks_passed']}/{s['bench_runs']} · "
                     f"after validator feedback {s['bench_s2_checks_passed']}/{s['bench_runs']}.")
    if report["chain"]:
        lines += ["", "## Chain cases", "", "| Case | Request | Checks | System 1 | System 2 | S2 flow |", "|---|---|---|---|---|---|"]
    for e in report["chain"]:
        def cell(side):
            issues = "; ".join(side["issues"]).replace("|", "/")
            return side["status"] + (f" — {issues}" if issues else "")
        lines.append(f"| {e['case']}{'' if report['repeats'] == 1 else '#' + str(e['repeat'] + 1)} | {e['text']}"
                     f"{' (screen: ' + ','.join(e['ui_scope']) + ')' if e.get('ui_scope') else ''} | {e['checks']} | "
                     f"{cell(e['s1'])} | {cell(e['s2'])} | {e['s2'].get('flow_status', '—')}"
                     f"{' · ' + str(e['s2'].get('revisions')) + ' revision' if e['s2'].get('revisions') else ''} |")
    if report["bench"]:
        lines += ["", "## Test bench (T01–T10)", "", "| Case | First answer (System 1) | After feedback (System 2) | Status |", "|---|---|---|---|"]
        for e in report["bench"]:
            lines.append(f"| {e['case']} | {e['s1']} | {e['s2']} | {e.get('system2_status', e.get('error', ''))} |")
    if report["replays"]:
        lines += ["", "## Replayed System 1 errors", "",
                  "The first draft is a recorded System 1 output (not generated in this run); the review and the "
                  "revision are live.", "", "| Case | Recorded model | Rule findings | Status | Final requirement |",
                  "|---|---|---|---|---|"]
        for e in report["replays"]:
            final = e["final"] or {}
            lines.append(f"| {e['case']} | {e['recorded_model']} | {', '.join(e['rule_findings']) or '—'} | {e['status']} | "
                         f"{final.get('action')} · branches {final.get('branch_ids')} · products {final.get('product_ids')} |")
    lines += ["", "Run ids point to full records (prompts, raw outputs, review steps, MCP traces) in logs/experiments.sqlite3;",
              "export them from the website's Verification log tab.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
