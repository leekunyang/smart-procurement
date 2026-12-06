"""Append-only experiment records and human reviews, persisted locally in SQLite."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from core import ROOT


def now():
    return datetime.now(timezone.utc).isoformat()


def db_path():
    return Path(os.environ.get("PROCUREMENT_LOG_DB", str(ROOT / "logs" / "experiments.sqlite3")))


@contextmanager
def connect():
    """Open, commit and always close: Windows cannot delete a database file left open."""
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL)")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def save_run(payload):
    record = {**payload, "id": uuid4().hex, "created_at": now(), "log_version": "1.0"}
    snapshot = json.dumps(record["catalog"], ensure_ascii=False, sort_keys=True)
    record["catalog_sha256"] = hashlib.sha256(snapshot.encode()).hexdigest()
    with connect() as con:
        con.execute("INSERT INTO runs VALUES (?, ?, ?)",
                    (record["id"], record["created_at"], json.dumps(record, ensure_ascii=False)))
    return record


def list_runs():
    with connect() as con:
        return [json.loads(row[0]) for row in con.execute("SELECT payload FROM runs ORDER BY created_at DESC")]


def save_review(run_id, verdict, expected, explanation, future_fix):
    if verdict not in ("pass", "fail", "uncertain"):
        raise ValueError("Unknown verdict")
    if not expected.strip() or not explanation.strip():
        raise ValueError("請填入正確結果與判定依據 / Expected result and evidence are required.")
    review = {"id": uuid4().hex, "run_id": run_id, "created_at": now(), "verdict": verdict,
              "expected": expected.strip(), "explanation": explanation.strip(), "future_fix": future_fix.strip()}
    with connect() as con:
        if not con.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone():
            raise ValueError("Run does not exist")
        con.execute("INSERT INTO reviews VALUES (?, ?, ?, ?)",
                    (review["id"], run_id, review["created_at"], json.dumps(review, ensure_ascii=False)))
    return review


def list_reviews():
    with connect() as con:
        return [json.loads(row[0]) for row in con.execute("SELECT payload FROM reviews ORDER BY created_at DESC")]


def export_json(runs, reviews):
    return json.dumps({"title": "AI Verification Log v1.0", "exported_at": now(),
                       "notice": "Only source=live_llm records are real model outputs. Offline demos are not AI failure evidence.",
                       "runs": runs, "reviews": reviews}, ensure_ascii=False, indent=2)


def export_markdown(runs, reviews):
    lines = ["# AI Verification Log v1.0", "",
             "Offline demos are not AI evidence. Automated checks cover structured fields only; human review is required.", ""]
    for run in runs:
        audit = run.get("audit") or {}
        lines.extend([f"## {run['id']}", "", f"- Time (UTC): {run['created_at']}",
                      f"- Source: {run['source']}", f"- Case: {run['case_id']}",
                      f"- Model: {run['metadata'].get('returned_model') or run['metadata'].get('requested_model')}",
                      f"- Response status: {run['metadata'].get('response_status')}",
                      f"- Latency: {run['latency_seconds']} s", f"- Snapshot SHA256: {run['catalog_sha256']}",
                      f"- Automated check: {audit.get('status', 'not run')}", "",
                      "### Request", "", json.dumps(run['request'], ensure_ascii=False, indent=2), "",
                      "### Original response (quoted)", ""])
        lines.extend("> " + line for line in run["raw_response"].splitlines())
        lines.extend(["", "### Automated diagnostics", "", json.dumps(audit, ensure_ascii=False, indent=2), ""])
        for review in reversed([r for r in reviews if r["run_id"] == run["id"]]):
            lines.extend([f"### Human review: {review['verdict']} ({review['created_at']})", "",
                          "Expected: " + review["expected"], "", "Evidence / diagnosis: " + review["explanation"], "",
                          "System 2 proposal: " + review["future_fix"], ""])
    lines.extend(["Full prompts, input snapshots, usage and response metadata are included in the JSON export.", ""])
    return "\n".join(lines)


def _requirement_line(req):
    if not req:
        return "none"
    keys = ("action", "branch_ids", "product_ids", "budget", "deadline_days", "fill_target", "allow_transfers")
    return ", ".join(f"{k}={json.dumps(req.get(k), ensure_ascii=False)}" for k in keys)


def _fenced(text):
    """Code block that survives model output which already contains ``` fences."""
    fence = "````" if "```" in (text or "") else "```"
    return [fence, text or "", fence]


def export_system2_markdown(runs, title="VERIFICATION_LOG — Stockwise System 2"):
    """English before/after log for System 2 records (chain assistant and test bench)."""
    chain = [r for r in runs if r.get("case_id") == "CHAIN_S2"]
    bench = [r for r in runs if r.get("flow_version") == "system2-bench-v1"]
    lines = [f"# {title}", "", f"Exported (UTC): {now()}", "",
             "Every record keeps the first System 1 draft, the review findings and the corrected result. "
             "Nothing is overwritten. All data is simulated; every plan is a recommendation and nothing is ordered.",
             "Offline-demo records use rules instead of a model and are not AI evidence. Replayed records re-review a "
             "recorded System 1 output; the replayed draft itself was not generated in that run. Manual-draft records "
             "review a proposal typed by a person; only their revision (if any) comes from the model.", ""]
    if chain:
        counts = {}
        for r in chain:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        lines += ["## Chain assistant (multi-agent System 2)", "", "| Status | Records |", "|---|---:|"]
        lines += [f"| {k} | {v} |" for k, v in sorted(counts.items())] + [""]
        for r in chain:
            planner = r.get("agents", {}).get("planner", {})
            reviewer = r.get("agents", {}).get("reviewer", {})
            lines += [f"### {r['id'][:8]} · {r['status']} · {r['source']}", "",
                      f"- Time (UTC): {r['created_at']}", f"- Request: {r['request']['text']}",
                      f"- On-screen branch scope: {r['request'].get('ui_branch_scope')}",
                      f"- Previous requirement: {_requirement_line(r.get('requirement_before'))}",
                      f"- Planner: {planner.get('model')} ({planner.get('prompt_version')}); "
                      f"reviewer: {reviewer.get('model')} ({reviewer.get('prompt_version')})",
                      f"- Data snapshot SHA256: {r.get('data_sha256')}", f"- Revisions: {r.get('revisions', 0)}",
                      f"- Latency: {r.get('latency_seconds')} s", ""]
            first = next((s for s in r["steps"] if s.get("agent") == "planner"), None)
            if first:
                heading = {"recorded": "**Recorded System 1 draft (replayed; not generated in this run)**",
                           "system1_live": "**System 1 draft (generated in this run, then reviewed by System 2)**",
                           "manual": "**Hand-written draft (entered by a person; not model output)**"}.get(
                    first.get("draft_kind", "recorded"), "") if first.get("replayed") else "**First draft (planning agent)**"
                lines += [heading, ""] + _fenced(first.get("raw_output") or json.dumps(first.get("parsed"), ensure_ascii=False)) +                          ["", f"Parsed requirement: {_requirement_line(r.get('requirement_initial'))}", ""]
            findings = []
            for s in r["steps"]:
                if s["stage"] != "review":
                    continue
                for i in s.get("issues", []):
                    findings.append(f"- attempt {s.get('attempt')} · rules · {i['code']}: {i['message_en']}")
                for i in s.get("active_issues", []):
                    findings.append(f"- attempt {s.get('attempt')} · review agent: {i['message_en']}")
                for i in s.get("overruled_issues", []):
                    findings.append(f"- attempt {s.get('attempt')} · review agent (overruled: {i['overruled_because']}): {i['message_en']}")
            lines += ["**Review findings**", ""] + (findings or ["- none"]) + [""]
            revision = next((s for s in r["steps"] if s["stage"] == "revise"), None)
            if revision:
                parsed = revision.get("parsed") or {}
                lines += ["**Correction (planner revision)**", "", f"Revised requirement: {_requirement_line(parsed.get('requirement'))}", ""]
            if r.get("requirement_final"):
                verification = r.get("verification") or {}
                passed = sum(c["ok"] for c in verification.get("checks", []))
                lines += ["**Final result**", "", f"- Executed requirement: {_requirement_line(r['requirement_final'])}",
                          f"- MCP tool: {r.get('tool')}", f"- Result verification: {passed}/{len(verification.get('checks', []))} checks passed",
                          f"- Answer: {(r.get('answer') or {}).get('en', '')}", ""]
            elif r.get("clarification"):
                lines += ["**Outcome: not executed**", "", r["clarification"]["message_en"], ""]
            elif r.get("error"):
                lines += ["**Outcome: error**", "", f"{r['error']['code']}: {r['error']['message_en']}", ""]
            elif r.get("answer"):
                lines += ["**Outcome**", "", r["answer"]["en"], ""]
    if bench:
        lines += ["## Test bench (validator feedback and one revision)", "",
                  "| Run | Case | First answer | After revision | Status |", "|---|---|---|---|---|"]
        for r in bench:
            first = r["attempts"][0]["audit"]["status"] if r.get("attempts") else "—"
            final = (r.get("final_audit") or {}).get("status", "—")
            lines.append(f"| {r['id'][:8]} | {r['case_id']} | {first} | {final if len(r.get('attempts', [])) > 1 else '(not needed)'} | {r.get('system2_status')} |")
        lines.append("")
        for r in bench:
            lines += [f"### {r['id'][:8]} · {r['case_id']} · {r.get('system2_status')}", "",
                      f"- Model: {r['metadata'].get('returned_model') or r['metadata'].get('requested_model')}",
                      f"- Budget {r['request']['budget']}, deadline {r['request']['deadline_days']} days, products {', '.join(r['request']['product_ids'])}", ""]
            for a in r.get("attempts", []):
                if a["role"] == "planner":
                    lines += [f"**Answer attempt {a['attempt']}** — validator: {a['audit']['status']}", ""] +                              _fenced(a["raw_response"]) + [""]
                    lines += [f"- {e}" for e in a["audit"]["errors"]] + [""]
    if not chain and not bench:
        lines += ["No System 2 records in this export.", ""]
    return "\n".join(lines)
