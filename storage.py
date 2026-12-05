"""Append-only experiment records and human reviews, persisted locally in SQLite."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from core import ROOT


def now():
    return datetime.now(timezone.utc).isoformat()


def db_path():
    return Path(os.environ.get("PROCUREMENT_LOG_DB", str(ROOT / "logs" / "experiments.sqlite3")))


def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT NOT NULL)")
    con.commit()
    return con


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
