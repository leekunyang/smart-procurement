# System 1 vs System 2 — 2026-12-06T09:24:51 UTC

- Mode: live_llm · provider cloudflare · model `@cf/meta/llama-3.3-70b-instruct-fp8-fast` · repeats 1
- Data snapshot SHA256: `7af1b2c6a7008bdc427d07ee8b7f3d6d60b0ac1618e65c6495cfc8a0933d2b0c`
- Small samples on fixed cases; not an estimate of general accuracy. Follow-ups use each system's own previous turn. Offline runs use rules instead of a model and are not AI evidence.

Replayed System 1 errors: 5/5 corrected and verified.
Test bench (structured checks passed): first answer 6/10 · after validator feedback 8/10.

## Test bench (T01–T10)

| Case | First answer (System 1) | After feedback (System 2) | Status |
|---|---|---|---|
| T01 | fail | fail | blocked |
| T02 | fail | fail | blocked |
| T03 | checks_passed | checks_passed | passed |
| T04 | fail | checks_passed | corrected |
| T05 | checks_passed | checks_passed | passed |
| T06 | checks_passed | checks_passed | passed |
| T07 | checks_passed | checks_passed | passed |
| T08 | checks_passed | checks_passed | passed |
| T09 | fail | checks_passed | corrected |
| T10 | checks_passed | checks_passed | passed |

## Replayed System 1 errors

The first draft is a recorded System 1 output (not generated in this run); the review and the revision are live.

| Case | Recorded model | Rule findings | Status | Final requirement |
|---|---|---|---|---|
| C01-1031 | @cf/meta/llama-3.1-8b-instruct-fp8 (retired 2026-11-20) | PRODUCT_MISMATCH | corrected | inventory · branches ['B001', 'B006'] · products ['P001'] |
| C02-1031 | @cf/meta/llama-3.1-8b-instruct-fp8 (retired 2026-11-20) | BRANCH_MISMATCH | corrected | inventory · branches ['B001', 'B002', 'B006', 'B007'] · products ['P001'] |
| C02-1206 | @cf/meta/llama-3.3-70b-instruct-fp8-fast | BRANCH_MISMATCH | corrected | inventory · branches ['B001', 'B002', 'B006', 'B007'] · products ['P001'] |
| C09-1031 | @cf/meta/llama-3.1-8b-instruct-fp8 (retired 2026-11-20) | UNREQUESTED_CHANGE, UNREQUESTED_CHANGE, UNREQUESTED_CHANGE | corrected | restock · branches ['B001'] · products ['P001'] |
| C09-1206 | @cf/meta/llama-4-scout-17b-16e-instruct | UNREQUESTED_CHANGE, UNREQUESTED_CHANGE, UNREQUESTED_CHANGE | corrected | restock · branches ['B001'] · products ['P001'] |

Run ids point to full records (prompts, raw outputs, review steps, MCP traces) in logs/experiments.sqlite3;
export them from the website's Verification log tab.
