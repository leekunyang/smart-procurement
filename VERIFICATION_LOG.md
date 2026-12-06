# VERIFICATION_LOG — Stockwise System 2

**Run date:** 2026-12-06 (UTC 09:20–09:27) · **Model:** `@cf/meta/llama-3.3-70b-instruct-fp8-fast` (Cloudflare Workers AI) for System 1, the planning agent and the review agent.
**Data snapshot SHA-256:** `7af1b2c6a7008bdc427d07ee8b7f3d6d60b0ac1618e65c6495cfc8a0933d2b0c` (simulated data; same snapshot for every run).
**Script:** `python scripts/system2_evaluation.py --live` (chain cases), then `--live --skip-chain --replays` (bench and replays).

Ground rules for reading this log:

- Every record is append-only in `logs/experiments.sqlite3`; the run ids below are the first 8 characters of each record id.
  The full per-record export (raw outputs, every review finding as recorded, verification checks) is in
  [docs/evaluation/2026-12-06-full-records.md](docs/evaluation/2026-12-06-full-records.md).
- One run per case. These are small fixed samples, not an estimate of general accuracy.
- Offline-demo results (rules in place of the model) are **not** included as evidence.
- *Replayed* records start from a System 1 output recorded earlier (October 31 with `llama-3.1-8b`, or December 6 with
  newer models). The replayed draft was not generated in this run; the review and the **revision are live**.
- `checks_passed` on the test bench means the structured checks passed, not that the whole answer is guaranteed correct.

## 1. Results at a glance

| Set | System 1 | System 2 | Notes |
|---|---|---|---|
| Chain assistant, 19 cases (C01–C19) | 14/19 correct | **19/19 correct** | System 2 ran the tool in 13 cases and asked the user in 6; no revision was needed in this run |
| Replayed System 1 errors, 5 records | 0/5 (recorded errors) | **5/5 corrected by the live planner and verified** | Rules and the review agent each flagged every error independently |
| Test bench T01–T10 (single-store purchase plans) | 6/10 `checks_passed` | **8/10 `checks_passed`** | T04, T09 corrected after validator feedback; T01, T02 still failed and were **blocked**, not shown as valid |
| Live System 1 draft reviewed by System 2 (review tab, 10:42 UTC), 1 case | wrong (7 branches for "Taipei + Taichung") | **corrected and verified** | Error and correction both generated in the same run (Section 2.6) |

Median System 2 latency on chain cases: 5.5 s (range 3.3–8.7 s), including two model calls, the MCP server start and all checks.

## 2. Before/after corrections

### 2.1 C01 — a valid but wrong product ID (run `c8a9d4bb`, replay of Oct 31 run `2beef68a`)

- **Request:** 比較 B001 和 B006 的 A4 紙庫存
- **System 1 (recorded, llama-3.1-8b):** `{"action": "inventory", "branch_ids": ["B001", "B006"], "product_ids": ["P012"]}` — P012 is *envelopes*.
  System 1 executed it and returned envelope stock (75, 100). Schema and ID checks passed because P012 exists.
- **Review:**
  - rules `PRODUCT_MISMATCH` — 「A4 紙」 in the text grounds to P001 A4 paper; the proposal has P012 Envelopes (missing P001, extra P012).
  - review agent (independent) — 「使用者要求比較 A4 紙庫存，但提出的產品是信封（P012）」
- **Revision (live planner):** `product_ids: ["P001"]`, branches unchanged. Second review: no findings.
- **After:** `get_branch_inventory` for B001/B006 × P001 (A4 paper: B001 = 0, B006 = 14). Result verification 3/3. Status **corrected**.

### 2.2 C02 — "Taipei" read as the whole north region (run `ea774c89`, replay of a raw output captured on Dec 6)

- **Request:** 比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出
- **System 1 (captured, llama-3.3-70b):** `branch_ids: ["B001","B002","B003","B004","B005","B006","B007"]` — adds New Taipei, Taoyuan and Hsinchu.
  The same model made the same mistake again in this evaluation's System 1 run (C02, run `f6ca21aa`).
  The October run with llama-3.1-8b made the opposite error and left out B002 (replay run `a5516d4d`, also corrected).
- **Review:**
  - rules `BRANCH_MISMATCH` — city sets are expanded from the data: Taipei = B001, B002; Taichung = B006, B007.
  - review agent — 「包含新北板橋店，不是台北或台中」
- **Revision (live planner):** `branch_ids: ["B001","B002","B006","B007"]`. Second review: rules pass; the review agent raised two findings
  that the rules had already settled from the user's words; both were **overruled** and kept in the record.
- **After:** 4 branches × A4 paper, verification 3/3. Status **corrected**.

### 2.3 C09 — a follow-up silently widened the request (run `ac74a3c5`, replay of Oct 31 run `e5787fe7`)

- **Previous requirement (C08):** restock B001 × P001 (A4 paper), budget 5,000, 3 days, top up to target, transfers allowed.
- **Request:** 改成預算一百元、一天內，而且不要調貨
- **System 1 (recorded):** `branch_ids: null, product_ids: null, budget: 100, deadline_days: 1, fill_target: false, allow_transfers: false`
  — `null` means *all branches and all products*, and the top-up setting was dropped.
- **Review:**
  - rules `UNREQUESTED_CHANGE` ×3 — the follow-up does not mention branches, products or top-up, so they must keep the previous
    values (B001, P001, top up), but the proposal changed all three.
  - review agent — 「使用者沒有指定分店，但是預設需求中有指定分店 B001」, and the same for the product.
- **Revision (live planner):** `mode: update`, `B001, P001, budget 100, 1 day, fill_target true, allow_transfers false`.
  Only budget, deadline and transfers changed.
- **After:** `plan_chain_restock`, verification **16/16** (scope, transfer permission, quotes, MOQ, subtotals, deadline, total, budget,
  coverage, balances, unmet needs, status, read-only, data version …). Status **corrected**.
  A second capture of the same failure from `llama-4-scout` (run `53fc6e39`) was corrected the same way.

### 2.4 T09 — a deadline that no supplier can meet (test bench, run `c927da55`)

- **Task:** 所有商品必須一天內到貨，不能延後。 P001 and P002, budget 10,000, deadline 1 day.
- **First answer (System 1):** bought P001 and P002 from S002 with `lead_days: 2`, total 1,190.
- **Validator** (same check as the MCP tool `validate_purchase_plan`): `ITEM 1 DEADLINE: 實際交期 2 天超過期限`, `ITEM 2 DEADLINE: …`.
  It sent back the errors plus source facts from `calculate_restock_plan` (no eligible quote within 1 day).
- **Revised answer:** `{"status": "unavailable", "items": [], "total_cost": 0, "unmet_needs": ["P001","P002"],
  "warnings": ["所有供應商的交貨期限都超過一天，無法滿足需求"]}` — validator: `checks_passed`. Status **corrected**.

### 2.5 T04 — a complete plan reported as partial (test bench, run `e400a5be`)

- **Task:** 便利貼需要補貨，請比較完整採購成本，不要只看單價。 Budget 400, 3 days.
- **First answer:** the right line (S003, 10 units × 25 = 250, within budget) but `status: "partial"`, `unmet_needs: ["P004"]` and the
  warning 「預算不足以滿足全部補貨需求」 — the budget was enough.
- **Validator:** `COMPLETENESS: unmet_needs 未正確列出…`, `STATUS: partial 必須有採購品項且仍有未滿足需求`; source facts: need 10,
  minimum full cost 250, full replenishment within budget = true.
- **Revised answer:** same line, `status: "full"`, `unmet_needs: []`, no false warning — `checks_passed`. Status **corrected**.

### 2.6 Live System 1 error corrected live (System 1 run `2ca4da16` → System 2 run `8765e0d5`, 10:42 UTC)

Run from the **Multi-agent review** tab's workbench, source *Live System 1 output → reviewed by System 2*. Unlike 2.1–2.3,
nothing here was recorded earlier: System 1 and System 2 both ran now, on the same sentence and the same snapshot.

- **Request:** 比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出
- **System 1 (live, llama-3.3-70b):** `branch_ids: B001–B007`, `product_ids: ["P001"]`. Run alone, System 1 executed it and answered
  「查到 7 筆分店商品庫存」, counting New Taipei, Taoyuan and Hsinchu as Taipei. This is the third time this model made this error
  (see 2.2).
- **Review of that draft:**
  - rules `BRANCH_MISMATCH` — expected B001, B002, B006, B007 from the words; extra B003, B004, B005.
  - review agent — 「包含新北板橋店，不是台北所有分店」 (correct) and 「缺少台中其他分店」 (**wrong**: both Taichung branches were
    already there). It was a false finding but caused no harm, because the draft was going back anyway on the rules' finding.
- **Revision (live planner):** `B001, B002, B006, B007`, P001. Second review: rules pass; the review agent's new finding
  (「新北不是台北」, about a field the rules had confirmed) was **overruled**.
- **After:** 4 rows (B001 = 0, B002 = 44, B006 = 14, B007 = 60), verification 3/3. Status **corrected**. Latency 8.7 s for the review
  (System 1's own call not included).

### 2.7 Hand-written draft (run `0c423fa6`, 10:43 UTC)

The same workbench with source *Paste any draft (JSON)*, default draft `{"action": "inventory", "branch_ids": ["B001","B006"],
"product_ids": ["P012"]}` for 「比較 B001 和 B006 的 A4 紙庫存」. Rules `PRODUCT_MISMATCH` and the review agent
(「product_id 是 P012，對應的是信封」) both flagged it; the live planner revised it to P001; verification 3/3. Status **corrected**.
This shows that the review is not tied to the planning agent: any proposal can be checked.

Full records: [docs/evaluation/2026-12-06-review-module-live.md](docs/evaluation/2026-12-06-review-module-live.md).

## 3. Where System 2 asked instead of acting

| Case | Request | System 1 (live) | System 2 (live) |
|---|---|---|---|
| C11 | B006 的 A4 紙庫存, while the page scope is B001 | Generic help text, no question about the conflict | `UI_SCOPE_CONFLICT`: buttons for B001 (screen), B006 (text) or both |
| C15 | B001 的筆還有多少？ | **Guessed** black + blue pen and ran the query | `AMBIGUOUS_PRODUCT`: black pen, blue pen or whiteboard marker? |
| C19 | 比較 A4 紙和白板筆清潔液的報價 | Routed the cleaner to **P009 whiteboard marker**; nothing ran only because System 1 cannot compare two products | `UNKNOWN_PRODUCT`: 白板筆清潔液 is not in the catalog |
| C10 | 台北信義店的3D列印筆 … 不能換成原子筆 | Generic help text | `UNKNOWN_PRODUCT` 3D列印筆; no substitution |
| C04, C05 | B999 / P999 | No tool ran; generic 「未能辨識有效的分店、商品或條件」 | `UNKNOWN_BRANCH` / `UNKNOWN_PRODUCT` with the ID named |

System 1 is scored "correct" on C10, C11 and C19 because no tool ran, but it gave the generic help text rather than a specific question.
In C19 its routing was actually wrong.

## 4. System 1 errors in the live chain run

| Case | System 1 output (live) | System 2 |
|---|---|---|
| C02 | Taipei + Taichung → B001–B007 | B001, B002, B006, B007 |
| C12 | Multi-product quotes: no tool (System 1 handles one product) | `compare_supplier_quotes` for P001 and P011; P011 reported as having **no quotes** (none invented) |
| C14 | Follow-up 「再加便利貼」 → `product_ids: ["P004"]`, A4 paper dropped | `["P001", "P004"]`, other fields unchanged |
| C15 | Ambiguous 「筆」 → guessed P002 + P003 | Asked |
| C17 | "Taipei and Kaohsiung" → B001, B010 (B002 missing) | B001, B002, B010 |

Full table with every case: [docs/evaluation/2026-12-06-chain-live.md](docs/evaluation/2026-12-06-chain-live.md).

## 5. The review agent is not trusted on its own

In 5 of the 13 executed chain cases (C02, C03, C16, C17, C18) the review agent returned `revise` although the proposal was correct.
Examples: it claimed New Taipei is not in the north region (C16), and that "Taipei" should not include B002 (C17).
Each finding was about a field the rules had already confirmed from the user's words, so the controller **overruled** it,
recorded the reason, and did not spend a revision. Without the deterministic rules these cases would have been sent back
for an unnecessary and possibly harmful revision. In the replays the same agent correctly flagged all 5 real errors, so it is useful,
but only as a second opinion on fields the rules leave open.

## 6. Not fixed (blocked)

| Case | First answer | After one revision | Outcome |
|---|---|---|---|
| T01 (run `9ab7336b`) | Total 3,305 vs recomputed 2,315; unmet list wrong | Total 6,535.5 vs recomputed 8,585 | **Blocked** — still inconsistent |
| T02 (run `c0395444`) | `unmet_needs` incomplete | Same purchase lines; `unmet_needs` extended but still wrong | **Blocked** |

The model could not produce a consistent multi-item plan after one round of feedback. System 2 does not loop further and does not
present either answer as valid. In the chain assistant, plans are computed by the deterministic `plan_chain_restock` tool, not
written by the model, so this weakness concerns model-written plans such as those on the single-store test bench.

## 7. Interpretation and limits

- On the chain assistant the gain in this run came from the planning agent's structured-requirement design and the conversation
  state (no revision was needed), plus the review rules turning ambiguous or unknown requests into questions. Corrections by
  revision were shown on the recorded errors (Section 2.1–2.3), on the bench (2.4–2.5), and on a live System 1 draft (2.6).
- The grounding rules cover this dataset's vocabulary. A test written for this log found 「白板筆清潔液」 being read as
  「白板筆」; it was fixed before the run (`ACCESSORY_SUFFIX` in `lexicon.py`) and is covered by a unit test.
- Same model family for planner and reviewer in this run; `REVIEWER_MODEL` can make the reviewer a different model.
- One sample per case; reruns can differ. The October 31 baseline used a model that has since been retired.

## 8. Reproduce

```bash
python scripts/system2_evaluation.py --offline                  # no model calls; wiring check only
python scripts/system2_evaluation.py --live --skip-bench        # 19 chain cases, System 1 and System 2
python scripts/system2_evaluation.py --live --skip-chain --replays   # test bench and replayed errors
```

In the website, the **Multi-agent review** tab's workbench reproduces these cases: *Replay a recorded System 1 error*
(Sections 2.1–2.3), *Live System 1 output → reviewed by System 2* (2.6), *Paste any draft* (2.7) and *Single-store purchase plan*
(2.4–2.5). Its *Correction history* and the **Verification log** tab export any set of records in this format.
