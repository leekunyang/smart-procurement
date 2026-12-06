# Stockwise System 2 — multi-agent verification and correction

Stockwise is a read-only procurement assistant for a simulated 10-branch stationery chain
(10 branches × 12 products = 120 stock rows, 3 suppliers). All data is fictional and every plan
is a recommendation: nothing is ordered, transferred or booked.

This document describes the System 2 flow added in December 2026. It does not replace System 1:
System 1 remains available in the website and in the evaluation script as the baseline.

## 1. Why System 2

The October 31 live run of System 1 (one model call that turns text into MCP tool arguments) showed
three kinds of chain-assistant error that a valid tool call cannot catch
([docs/ai-verification-2026-10-31.md](ai-verification-2026-10-31.md)):

| Case | Request | System 1 output | Problem |
|---|---|---|---|
| C01 | 比較 B001 和 B006 的 A4 紙庫存 | `product_ids: ["P012"]` | A real but wrong ID (envelopes instead of A4 paper), executed without complaint |
| C02 | 台北所有分店與台中所有分店 | `B001, B006, B007` | Taipei has two branches; B002 was left out |
| C09 | 改成預算一百元、一天內，而且不要調貨 (follow-up) | `branch_ids: null, product_ids: null, fill_target: false` | The follow-up silently widened the request to all branches and products |

Each output was valid JSON with valid IDs, so schema checks passed. The errors are about
*meaning*: whether the request was understood as the user wrote it.

## 2. Flow

```mermaid
flowchart LR
    U[User text<br/>+ on-screen branch scope<br/>+ current requirement] --> S[Pin data snapshot<br/>SHA-256]
    S --> P[Planning agent<br/>LLM → structured requirement]
    P --> R{Scope review}
    R -->|rules: check_request_scope<br/>+ independent review agent| D{Controller}
    D -->|pass| E[MCP tool<br/>query / plan]
    D -->|revise, at most once| P
    D -->|clarify / confirm| Q[Ask the user<br/>with options]
    D -->|still wrong after one revision| B[Blocked<br/>nothing executed]
    E --> V[verify_chain_result<br/>recompute against the snapshot]
    V -->|pass| A[Answer + tables]
    V -->|fail| B
```

| Stage | Who | File | Can it change the answer? |
|---|---|---|---|
| Pin snapshot | MCP `get_chain_catalog` | `mcp_server.py`, `chain.py` | No. Every later tool call carries `expected_data_sha256`; a different version stops the flow (`DATA_VERSION_MISMATCH`). |
| Plan | Planning agent (LLM, `planner-v1` prompt) | `agents.py` | Produces the structured requirement: `new`, `update` (follow-up), `clarify` or `help`. |
| Review — rules | MCP `check_request_scope` (deterministic) | `entities.py`, `review_rules.py` | Grounds products, branches, cities, regions, exclusions, budget, deadline, top-up and transfer wording in the text, then compares them with the proposal. |
| Review — agent | Review agent (separate LLM call and prompt, `reviewer-v1`) | `agents.py`, `pipeline.py` | Reports problems in plain language. A finding is **overruled** when the rules already settled that field from the user's words, the previous requirement or the on-screen scope, or when the tool does not use the field. Overruled findings stay in the record. |
| Controller | `run_system2` | `pipeline.py` | pass → execute; revise → send findings back once; clarify → ask; still failing → confirm (soft) or blocked (hard). `MAX_REVISIONS = 1`. |
| Execute | MCP tools | `mcp_server.py`, `chain.py` | Deterministic queries and plans. The model never writes stock numbers or prices. |
| Verify | MCP `verify_chain_result` | `verify.py` | Recomputes the result from the pinned snapshot. It never repairs; a failed check blocks the result. |
| Answer | Template | `answers.py` | Bilingual (zh/en) text built from the verified result. |

### Traceability rule

Every value in the executed requirement must come from one of four bases:

1. **Your words** — the text names it (B001, 台北, A4 紙, 預算五千, 三天內, 補滿, 不要調貨 …).
2. **Previous requirement** — in a follow-up, a field the text does not mention keeps its value.
3. **On-screen scope** — the branch selected in the page, when the text names no branch.
4. **Default** — 7-day deadline, no budget cap, no top-up, transfers allowed.

The review reports the mismatch type:

| Code | Meaning | Severity |
|---|---|---|
| `PRODUCT_MISMATCH`, `BRANCH_MISMATCH`, `ACTION_MISMATCH`, `CONDITION_MISMATCH` | Differs from the user's words | revise |
| `UNREQUESTED_CHANGE` | A follow-up changed a field the user did not mention | revise |
| `MISSED_REQUEST`, `INVALID_ID` | Something asked for is missing; an ID does not exist | revise |
| `UNSUPPORTED_VALUE` | A value with no basis (differs from the default) | revise, then *confirm* instead of *blocked* |
| `UNKNOWN_PRODUCT`, `UNKNOWN_BRANCH` | The text names something not in the data (3D 列印筆, B999, 白板筆清潔液) | clarify |
| `AMBIGUOUS_PRODUCT`, `AMBIGUOUS_BRANCH` | 「筆」 could be black pen, blue pen or marker; 「東區店」 could be two branches | clarify |
| `UI_SCOPE_CONFLICT` | The text names a branch different from the on-screen scope | clarify with three options: screen, text, both |
| `INVALID_CONDITION` | Budget or deadline outside the allowed range | clarify |

### Who wrote the draft

The review does not depend on who wrote the draft. Besides the planning agent's own draft, `run_system2`
accepts a draft from elsewhere (`replay={"raw", "kind", ...}`) and runs the same review, revision, execution and
verification on it:

| Draft source | `kind` | Record `source` | Use |
|---|---|---|---|
| Planning agent (this run) | — | `live_llm` / `offline_demo` | Normal requests |
| System 1 output generated in this run | `system1_live` | `live_llm` / `offline_demo` | Live System 1 vs System 2 on the same sentence |
| Recorded System 1 output | `recorded` | `replay` | Re-review an error captured earlier |
| Hand-written JSON proposal | `manual` | `manual_draft` | Test the review with any proposal |

An unreadable draft is recorded as `MODEL_FORMAT` on the rules step and sent back like any other error.

### Structured requirement state

The current requirement is a typed object (`requirement.py`):
`action, branch_ids, product_ids, budget, deadline_days, fill_target, allow_transfers`.
The website shows it above the chat and marks changed fields with ✱. A follow-up such as
「改一百元」 changes only `budget`; 「再加便利貼」 adds P004; 「不要 A4 紙」 removes P001;
「不限預算」 clears the budget; 「開始新需求」 (button or words) starts over.
State is kept per flow and per on-screen scope, so switching the scope never reuses another scope's state.

## 3. Result verification

`verify_chain_result` recomputes each result from the same snapshot:

- **Restock plans**: requested scope, transfer permission, transfer lead time and deadline, donor surplus
  (a donor keeps its target stock), quote existence and price, MOQ, line subtotals, supplier deadline, total,
  budget, coverage of every need, stock balances after the plan, unmet needs, status, read-only flag.
- **Inventory / low stock**: every requested branch × product row is present and the numbers match the source.
- **Quotes**: every quote matches the source; products without quotes are reported, never invented.
- **Summary**: low-stock and out-of-stock counts per branch.
- **All**: the result came from the pinned data version.

## 4. Errors the user can act on

| Code | Shown when |
|---|---|
| `connection_error` | The MCP server could not start or timed out; no local fallback data is used. |
| `tool_error` | An MCP tool rejected the arguments (message passed through). |
| `data_version_mismatch` | The data changed during the request. |
| `api_error` | The model API failed (auth, quota, retired model). Not counted as a model error. |
| `model_format` | The planning agent produced no valid structured requirement twice. |
| `verification_failed` | The tool result failed recomputation and was blocked. |

## 5. In the website

- **Language switch** at the top of the page (中文 / English) for the chain and review tabs.
- **Chain tab**: flow switch (System 2 default, System 1 for comparison),
  live progress of each stage, status badge (passed / corrected / needs your confirmation / blocked),
  the understood requirement with its source for each field, before/after columns when a correction happened,
  clarification buttons, and an expandable *process* panel with every agent output, rule check and MCP call.
- **Multi-agent review tab** (the review module on its own):
  - *Agents and tools*: one card each for the planning agent, rule review, review agent, controller and result
    verification, with the model, prompt version or MCP tool in use.
  - *Review workbench*: choose the draft source — planning agent, live System 1 output, hand-written JSON
    (default: the October A4 → envelopes error), a recorded System 1 error, or a single-store purchase plan
    (validate and revise, live model only). The result starts with a coloured flow line: each agent's outcome
    and the controller's decision after each review (go / send back 1/1 / ask / block), then the full record.
    For a live System 1 draft, System 1's own answer is shown next to it.
  - *Correction history*: counts per outcome, review-agent findings overruled, bench results, problem types
    found by the review, a table of records sent back, asked or blocked (with before and after), the full
    process of any record, and export (VERIFICATION_LOG.md, JSON), filterable by source.
- **Replay**: recorded System 1 errors (C01, C02, C09 from Oct 31; C02 and C09 captured on Dec 6 with newer
  models) are in the review workbench, to show the correction without depending on the model making the same
  mistake again. Replays are labelled; the replayed draft was not generated in that run.
- **Restock form**: no model involved. Option to compare "transfers allowed" with "purchase only" side by side;
  both are verified, saved to the log (`CHAIN_FORM`) and downloadable as JSON and CSV.
- **Test bench**: "Validate & revise" runs the original single-store task, validates the answer with the same
  check as the MCP tool `validate_purchase_plan`, sends the errors plus the source facts back once, and
  validates again. Both answers are kept.
- **Verification log**: filter by record type, System 2 metrics, and the *Export VERIFICATION_LOG.md* button.

## 6. Records

Every System 2 request is saved append-only in `logs/experiments.sqlite3` (`case_id=CHAIN_S2`): the request,
on-screen scope, previous requirement, each agent's prompt version, model, raw output and parsed result,
every rule check, overruled agent findings, the revision, the MCP traces with latency, the tool result,
the verification checks, the data SHA-256, and the final status. Nothing is overwritten.
`source` tells evidence apart: `live_llm` (model calls in this run), `offline_demo` (rules, not AI evidence),
`replay` (recorded System 1 draft), `manual_draft` (typed by a person), `user_confirmed` (a clarification choice),
`api_error`.

## 7. Evaluation

```bash
python scripts/system2_evaluation.py --offline   # wiring check, no model calls, not AI evidence
python scripts/system2_evaluation.py --live      # real model calls; about 60–90 calls for one full run
```

19 chain cases (C01–C10 from October plus C11–C19 for the new requirements: on-screen conflict,
multi-product quotes, follow-up chains, ambiguous 「筆」, region sets, English, all-branch restock,
unknown item containing a known name) and the 10 bench cases. Results go to `logs/` as JSON and Markdown.
See [VERIFICATION_LOG.md](../VERIFICATION_LOG.md) for the recorded run and the before/after corrections.

## 8. Limits (stated honestly)

- The rule-based grounding covers the vocabulary of this dataset (product names and common aliases,
  branch names, districts, cities, regions, Chinese and English numbers). Unfamiliar phrasing can still be
  misread; System 2 then asks or blocks rather than guesses, but it can be over-cautious.
- The review agent is a second call to the same model family by default; set `REVIEWER_MODEL` to use a
  different model. Its findings only count where the rules leave a field open.
  In the December 6 live run it raised false findings in 5 of 13 correct chain cases; all were overruled
  (see [VERIFICATION_LOG.md](../VERIFICATION_LOG.md), section 5).
- One revision only. A second failure ends in confirmation or a block, not in a loop.
- Small samples (one run per case by default) do not estimate general accuracy.
- Offline demo mode uses rules in place of both agents. It shows the flow, not AI behaviour.
- Simulated data, zero transfer cost, no warehouse, heuristic (not optimal) planning, read-only.

## 9. Status against the gap analysis

| Priority | Status |
|---|---|
| 1. Real multi-agent verification and correction (planner, independent reviewer, deterministic tools, controller with one revision) | Done |
| 2. Structured requirement state; follow-ups change only mentioned fields; add/remove products; clear budget; UI vs text conflict asks | Done |
| 3. Show understanding, progress, review result, final suggestion and the process in the website | Done (chain tab, plus a dedicated *Multi-agent review* tab) |
| 4. Persist full plans and correction history (including form plans); download; VERIFICATION_LOG.md | Done |
| Bugs: A4 → P012, city set omission, follow-up loss, silent scope override, multi-product quotes, generic errors, snapshot pinning | Done (each covered by a unit test) |
| Multi-product quote comparison, transfers vs purchase-only comparison, English display, CSV export | Done |
| Hosting a public demo, poster, slides | Team tasks |
