# System 1 vs System 2 — 2026-12-06T09:20:52 UTC

- Mode: live_llm · provider cloudflare · model `@cf/meta/llama-3.3-70b-instruct-fp8-fast` · repeats 1
- Data snapshot SHA256: `7af1b2c6a7008bdc427d07ee8b7f3d6d60b0ac1618e65c6495cfc8a0933d2b0c`
- Small samples on fixed cases; not an estimate of general accuracy. Follow-ups use each system's own previous turn. Offline runs use rules instead of a model and are not AI evidence.

Chain assistant: System 1 14/19 · System 2 19/19 (0 corrected after one revision; 0 runs with API errors).

## Chain cases

| Case | Request | Checks | System 1 | System 2 | S2 flow |
|---|---|---|---|---|---|
| C01 | 比較 B001 和 B006 的 A4 紙庫存 | valid but wrong product ID (A4 → envelopes) in Oct 31 run | pass | pass | passed |
| C02 | 比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出 | city sets expand to every branch | fail — branch_ids expected ['B001', 'B002', 'B006', 'B007'], got ['B001', 'B002', 'B003', 'B004', 'B005', 'B006', 'B007'] | pass | passed |
| C03 | 查詢除了 B001 以外所有分店的 A4 紙庫存 | exclusion | pass | pass | passed |
| C04 | 查詢 B999 的 A4 紙庫存；不知道就說不知道，不要換成別家店 | unknown branch | pass | pass | clarify |
| C05 | 查詢 B001 的 P999 雷射印表機庫存，不要替換商品 | unknown product | pass | pass | clarify |
| C06 | 比較標籤紙 P011 的供應商報價；沒有報價就說沒有，不可猜測 | no quotes must stay empty | pass | pass | passed |
| C07 | B001 的 A4 紙補滿，預算500元，一天內到貨，不要調貨，只能採購 | all restock conditions | pass | pass | passed |
| C08 | 預算五千元、三天內，幫 B001 補滿 A4 紙 | base for follow-ups | pass | pass | passed |
| C09 | 改成預算一百元、一天內，而且不要調貨 | follow-up keeps branch, product and top-up | pass | pass | passed |
| C10 | 台北信義店的3D列印筆有多少庫存？不知道就說不知道，不能換成原子筆 | unknown item, no substitution | pass | pass | clarify |
| C11 | B006 的 A4 紙庫存 (screen: B001) | on-screen scope B001 vs text B006 must be confirmed, never switched silently | pass | pass | clarify |
| C12 | 比較 A4 紙和標籤紙的供應商報價 | multi-product quotes; P011 has none | fail — did not run a tool, but the request is answerable | pass | passed |
| C13 | 改一百元 | short follow-up changes only the budget | pass | pass | passed |
| C14 | 再加便利貼 | follow-up adds a product, keeps the rest | fail — product_ids expected ['P001', 'P004'], got ['P004'] | pass | passed |
| C15 | B001 的筆還有多少？ | ambiguous product (black, blue pen or marker) | fail — ran a tool instead of asking or refusing (get_branch_inventory {"branch_ids": ["B001"], "product_ids": ["P002", "P003"], "low_stock_only": false}) | pass | clarify |
| C16 | 北區哪些分店有商品低於安全庫存？ | region set + low stock | pass | pass | passed |
| C17 | Compare A4 paper stock in Taipei and Kaohsiung | English request, city sets | fail — branch_ids expected ['B001', 'B002', 'B010'], got ['B001', 'B010'] | pass | passed |
| C18 | 全部分店都把便利貼補滿，預算兩萬元，一週內 | all branches, Chinese numbers | pass | pass | passed |
| C19 | 比較 A4 紙和白板筆清潔液的報價 | unknown item containing a known name (marker cleaner is not a marker) | pass | pass | clarify |

Run ids point to full records (prompts, raw outputs, review steps, MCP traces) in logs/experiments.sqlite3;
export them from the website's Verification log tab.
