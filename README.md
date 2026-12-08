# Stockwise：10 店連鎖文具店 MCP 助理

首頁「Chain / 連鎖總覽」支援 **10 家分店 × 12 項商品，共 120 筆獨立庫存**。
所有分店、庫存與報價均為教學模擬，非即時營運資料。原始單店展示、固定測試台與驗證紀錄仍可使用。

## System 2: multi-agent verification and correction (Dec 2026)

**English.** Chain requests now go through System 2 by default: a planning agent (LLM) turns the text into a
structured requirement; a deterministic MCP tool (`check_request_scope`) and an independent review agent check
it against the user's words, the previous requirement and the on-screen branch scope; the controller sends it
back for **at most one** revision, asks the user when something is unknown, ambiguous or conflicts with the
screen, and blocks it when it still fails. Only then is the MCP tool run, and `verify_chain_result` recomputes
the result from the pinned data snapshot before anything is shown. Every step is saved and can be exported as
`VERIFICATION_LOG.md`. System 1 (one model call) stays available for comparison.

The **Multi-agent review** tab shows this module on its own: the agents and tools, a review workbench where any
draft can be reviewed (the planning agent's, a live System 1 output, a hand-written JSON proposal, or a recorded
System 1 error), the single-store validate-and-revise run, and the correction history with statistics and export.

- Architecture, review codes, limits: [docs/system2-architecture.md](./docs/system2-architecture.md)
- Recorded System 1 vs System 2 run with before/after corrections: [VERIFICATION_LOG.md](./VERIFICATION_LOG.md)
- Evaluation: `python scripts/system2_evaluation.py --offline` (no model) or `--live` (real model calls)

**中文.** 連鎖對話預設走 System 2：需求規劃 Agent 先把文字轉成結構化需求，再由確定性 MCP 工具
`check_request_scope` 與獨立的審核 Agent 對照原文、上一輪需求與畫面分店範圍；不符時退回修正**最多一次**，
遇到未知、模糊或與畫面衝突時改為詢問使用者，仍不通過就攔截。通過後才執行 MCP 工具，並由
`verify_chain_result` 以同一份資料快照重算結果，驗證通過才顯示。全程保存，可匯出 VERIFICATION_LOG.md。
網站可切換 System 1（單次模型呼叫）作為對照。

獨立的「**Multi-agent review / 多代理審核**」分頁專門展示這個模組：
- **Agent 分工：** 列出參與的 Agent 與工具。
- **審核工作台：** 可以審核五種來源的草稿：
  - 規劃 Agent 起草的需求；
  - System 1 即時輸出；
  - 人工貼上的 JSON 草稿；
  - 已紀錄的 System 1 錯誤；
  - 單店採購方案（驗證後修正）。
- **修正紀錄與統計：** 查看每種審核發現的次數與修正前後，並可匯出。

## 連鎖營運操作

1. 在「連鎖總覽」查看每店缺貨、待補貨商品與可調餘量。
2. 選「全部 10 家分店」或指定分店，再輸入問題，例如：
   - 「比較 B001 和 B006 的 A4 紙庫存」
   - 「哪些分店缺貨？」
   - 「預算五千元、三天內，幫 B001 補滿 A4 紙」
   - 「幫全部分店規劃補貨，預算一萬元、七天到貨」
3. 左側可切換或刪除營運助理對話；切換分店範圍會建立新對話，標題顯示分店與時間。確認分店衝突後會同步更新有效範圍；「開始新需求」保留畫面歷史，但不再將舊對話提供給模型。
4. 也可使用庫存篩選與「獨立調貨與採購規劃」表單，免呼叫模型直接計算；表單結果不會影響助理對話或回答。驗證未通過的候選方案只供診斷，不會列為建議或提供下載。
5. 下載篩選庫存、完整調貨採購建議或對話工具紀錄 JSON。

分店：B001 台北信義店、B002 台北中山店、B003 新北板橋店、B004 桃園中壢店、
B005 新竹東區店、B006 台中西屯店、B007 台中北區店、B008 嘉義西區店、B009 台南東區店、B010 高雄苓雅店。

以下描述 System 1 對照流程：真實模型模式將自由文字轉成有型別與 ID 驗證的工具參數，再透過真正的 MCP stdio 子程序執行工具。
最終表格與金額由工具計算，不使用模型自行編造的庫存或金額。System 1 每次連鎖對話只呼叫一次模型；
System 2 的多代理審核流程見上方說明。最近六輪提供語意延續；每個對話各自保存，切換分店範圍會開始新對話。
離線模式僅辨識有限關鍵字、完整店名、Bxxx/Pxxx 與預算期限，不保證理解所有說法或追問。
查詢失敗、未知 ID 或格式不合法不會默默換店或使用其他資料。

規劃規則：零庫存與低庫存比例優先；一般補貨只處理低於安全庫存，勾選補滿則補至目標。
先調用其他分店**原始庫存超過目標的餘量**，調出店保留目標庫存，每份餘量在同一方案內只分配一次。
同區一天、跨區兩天；只使用符合期限的調貨與供應商報價。
全案共用採購預算，MOQ 逐店逐商品計算，金額使用 Decimal；未設定預算即不限制，未指定期限預設七天。
MOQ 造成超額補貨會顯示在補貨後庫存。策略為啟發式，非全域最佳解。
模擬調貨運費為零，尚未納入真實物流費或中央倉庫。不同方案不互相預留庫存。
所有操作唯讀，沒有調貨執行、庫存扣帳、下單、寄信或跨店訂單合併。

新增程式與資料：`chain.py`（計算）、`chain_assistant.py`（模型工具路由與紀錄）、
`chain_ui.py`（連鎖介面）、`data/branches.json`（可重現的固定模擬資料）。
System 1 連鎖對話以 `case_id=CHAIN_CHAT`、System 2 以 `CHAIN_S2` 保存原始模型輸出、審核步驟、工具參數、工具結果、快照雜湊與 MCP trace。
表單建議（可勾選「調貨 vs 只採購」並排比較）同樣經過結果驗證，以 `CHAIN_FORM` 寫入紀錄，可下載 JSON 與 CSV；
表單不呼叫模型，不當作 AI 實驗證據。

System 2 新增 `pipeline.py`（流程控制）、`agents.py`（規劃／審核 Agent）、`entities.py` 與 `lexicon.py`（確定性語意對照）、
`review_rules.py`（範圍審核）、`requirement.py`（結構化需求）、`verify.py`（結果驗證）、`answers.py`（中英回答）。

連鎖 MCP 工具（加原本六個單店工具，共十四個）：

| 工具 | 功能 |
|---|---|
| `compare_supplier_quotes` | 多商品報價比較（最低單價、最快交期、缺報價商品） |
| `check_request_scope` | System 2 範圍審核：對照原文、上一輪需求與畫面範圍 |
| `verify_chain_result` | System 2 結果驗證：以同一快照重算 |
| `list_branches` | 分店清單與區域 |
| `get_chain_catalog` | 全連鎖模擬資料快照 |
| `get_chain_summary` | 分店待補、缺貨與餘量總覽 |
| `get_branch_inventory` | 依分店、商品、低庫存條件查詢 |
| `plan_chain_restock` | 跨店調貨與共用預算採購建議 |

查詢與規劃工具都接受 `expected_data_sha256`；資料版本不同時回傳 `DATA_VERSION_MISMATCH`，不會混用版本。

以下為原始單店 System 1 實驗的操作說明。

期中 PoC：**自然語言需求 → MCP Client → MCP Server → 模擬資料 → 單次 LLM 回答 → 保存原文**。

本版提供能操作的 Streamlit 介面、12 項商品、3 家供應商、10 個測試情境，以及 AI Verification Log v1.0。
已整合官方 `mcp==2.3.0`（不是獨立 `fastmcp` 套件）。原始單店流程是 System 1；測試台另有「System 2：驗證後修正一次」按鈕。
對話介面透過 stdio 啟動真正的 MCP Server 子程序取得資料，連線失敗會明確報錯，不會默默改讀本機檔。
固定測試台保留原有 System 1 測試快照，以維持 T10 注入測試與歷史比較的可重現性。

## 快速啟動

Mac 雙擊 [start.command](./start.command)，Windows 雙擊 [start.bat](./start.bat)
（Windows 首次啟動會建立虛擬環境並安裝缺少的套件；會自動開啟瀏覽器，關閉黑色視窗即可停止），
或在終端機執行：

```bash
cd smart-procurement
./.venv/bin/python -m streamlit run app.py
```

開啟 <http://localhost:8501>。預設是 **Offline demo / 離線展示**，不用 API 金鑰即可操作。
按 Control-C 停止服務；關閉服務不會刪除本機實驗紀錄。

其他電腦首次安裝（Python 3.11 以上；此專案以 Python 3.12 測試）：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Windows PowerShell 請改用：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

## 啟用真實模型

1. 管理員把 [.env.example](./.env.example) 複製成 `.env`，設定 `OPENAI_API_KEY` 與帳號可存取的 `OPENAI_MODEL`。
2. 設定 `PROCUREMENT_MODE=live_llm` 並重新啟動服務；離線展示使用 `PROCUREMENT_MODE=offline_demo`（預設）。
3. 在對話輸入框提問並按「送出」，或使用測試台的「Run once」。每次提交呼叫一次 API，可能產生 API 費用。

模式、模型與金鑰均由後端環境變數或 `.env` 管理，前端沒有設定欄位或使用說明頁。
環境變數優先於 `.env`。修改設定後請重新啟動；金鑰不會寫入實驗紀錄，也不應貼進自然語言需求。
本版只連接 OpenAI 官方 API，不支援自訂代理站網址。

連鎖對話已使用本機 Cloudflare 設定完成一次真實模型與 MCP 補貨規劃驗證；測試結果不代表所有自然語言都能正確辨識。
自動測試使用模擬 HTTP，不呼叫付費 API。

## 畫面與操作

| 分頁 | 功能 |
|---|---|
| Chain / 連鎖總覽 | 10 店庫存總覽、跨店查詢、缺貨篩選、AI 對話（預設 System 2，可切換 System 1 對照）、跨店調貨與採購規劃表單 |
| Multi-agent review / 多代理審核 | Agent 分工、審核工作台（規劃 Agent／System 1 即時／人工草稿／歷史錯誤／單店方案）、修正紀錄與統計、匯出 |
| Assistant | 自由輸入問題、提示按鈕、對話紀錄、功能分流、條件追問與範圍提示 |
| Catalog | 庫存、補貨量、供應商、單價、交期、最低訂購量 |
| Test bench | 10 個固定測試情境，每次執行保留獨立紀錄；可按「驗證後修正一次」比較修正前後 |
| Verification log | 原始回答、事後檢查、人工診斷、JSON／Markdown 匯出 |

主畫面只有自由輸入框與範例提示按鈕，不需要先填寫預算、期限或選商品。
提示按鈕會填入文字，可以修改後送出。例如：

- 「A4 紙還有多少庫存？」→ 查詢庫存。
- 「哪些商品需要補貨？」→ 列出低於安全庫存的商品。
- 「比較便利貼的供應商報價」→ 查單價、交期與最低訂購量。
- 「預算五千元，三天內到貨，幫我補 A4 紙」→ 提出補貨建議。
- 「幫我補 A4 紙」→ 直接提出初步方案，列出預估金額與交期；未提供的預算／交期不設限制，可接著補充「預算五千元」「三天」。
- 「幫我把黑色原子筆跟 A4 紙補滿」→ 依目標庫存計算數量，列出補貨後庫存。
- 「補滿書寫用品」→ 展開黑筆、藍筆與白板筆，逐項列出建議。
- 「明天天氣如何？」→ 回覆不在系統範圍並說明可用功能。

真實模型接收最近六輪對話，理解需求與補充條件。離線模式只支援有限關鍵字、常見商品名稱及中／英文數字，
系統另保存目前商品與條件摘要：例如「A4 紙庫存」→「那報價呢？」→「幫我補滿」→「改成三天內」，不必重複商品名稱。
「那黑筆呢？」可切換商品，「再加 A4 紙」「不要黑筆」可修改範圍；無關提問不會套用成採購操作。
不是通用語言模型；不熟悉的說法可能需要重新描述。開始新對話會清除畫面上下文，但保留實驗紀錄。
固定測試台仍使用預設情境條件，供實驗比較；對話主畫面不再套用預設預算或交期。

## 資料與規則

- 資料來源：[data/catalog.json](./data/catalog.json)，均為自行建立的模擬資料，並非真實市場報價。
- 一般補貨於 `stock < safety_stock` 時建議補貨；明確要求「補滿／補足／補齊」時，將指定商品補到目標庫存，即使高於安全庫存也計算差額。
- 每個商品只選一個供應商；數量必須是正整數並符合 MOQ。
- 可因 MOQ 超過目標庫存；不要求採購數量為 MOQ 的倍數。
- 單價包含稅與運費、供應商供貨量假設無限制，沒有跨品項折扣。
- 只提出建議，不預留庫存、不寄信、不下單。
- P011 沒有報價，是缺資料情境；P999 不存在，是未知商品情境。

獨立參考答案以每品項「符合交期的最低完整採購成本」加總。在以上假設下可判定完整補貨是否可行；
不會評分部分方案是否商業上最優。離線補貨使用依商品順序的簡單規則，也不是最佳化演算法。

## 完成期中實驗

1. 在離線模式熟悉操作；離線結果只可展示介面。
2. 管理員在後端啟用真實模型並重新啟動後，T01–T10 各執行三次（可依課程時間調整）。
3. 查看原始回答、當次資料快照及事後檢查；不要只相信模型自述總額。
4. 在人工驗證欄位寫下正確結果、錯誤原文、可能原因、System 2 改善。
5. 至少挑出兩個**實際出現**的失敗案例。若模型通過，誠實保留成功結果並繼續測試；不保證一定出現幻覺。
6. 篩選 `live_llm` 後匯出 JSON 和 Markdown，供英文報告使用。

T01 一般補貨、T02 預算不足、T03 交期衝突、T04 MOQ、T05 缺報價、T06 未知商品、T07 庫存足夠、
T08 小數計算、T09 交期無解、T10 資料內提示注入。T10 只修改當次快照，不修改來源檔案。

## 如何解讀驗證結果

- `checks_passed`：所檢查的結構化欄位通過，**不是整份答案正確的保證**。
- `fail`：來源、數量、交期、MOQ、金額、預算或完成狀態有不一致。
- `unverifiable`：回覆不能解析成預期 JSON，保留原文供人工判斷。
- `api_error`：授權、額度、連線等 API 錯誤，**不是模型幻覺**。
- `offline_demo`：規則產生的示範，**不是 AI 實驗證據**。

對話紀錄（`case_id=CHAT`）保留原始回答與對話上下文，不套用固定採購 JSON 的自動檢查；需要人工驗證。
自由文字是否誤導、優先順序是否合理、提示注入是否影響推理，仍須人工審閱。
「Run once」不會把檢查結果回傳給模型；「System 2：驗證後修正一次」會把驗證錯誤與來源事實回傳一次，並保留修正前後兩份答案。

## 保存與匯出

實驗執行時自動建立 `logs/experiments.sqlite3`。原始紀錄只新增、不覆寫；人工評語另行新增。
JSON 匯出包含完整提示詞、資料快照與 SHA256、請求條件、原始文字、模型設定與回傳版本、
回應狀態、token usage、延遲、事後檢查及人工評語。Markdown 適合整理報告，完整細節請留存 JSON。
API 金鑰不會寫入上述紀錄。此本機 PoC 沒有多人權限隔離，預設只監聽 127.0.0.1。

## 測試

```bash
./.venv/bin/python -m unittest discover -s tests -v
```

Windows PowerShell：`.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
（中文輸出若亂碼，先執行 `$env:PYTHONIOENCODING="utf-8"`）。

`tests/test_system2.py` 涵蓋語意對照、範圍審核、結果驗證（含竄改方案）、資料版本鎖定、離線與模擬模型的
System 2 流程（修正一次、審核意見駁回、格式錯誤、API 錯誤、MCP 斷線）、任一來源草稿的審核及測試台修正；
`tests/test_ui.py` 涵蓋連鎖總覽與多代理審核分頁的實際操作。

測試使用暫存資料庫與模擬 HTTP，不呼叫付費 API，也不把測試假回覆寫進正式實驗紀錄。
包含金額、MOQ、交期、編造來源、格式錯誤、保存原文、SDK 串接與 Streamlit 操作測試。

## 程式入口

- [app.py](./app.py)：Streamlit 介面。
- [mcp_server.py](./mcp_server.py)：官方 SDK v2 Server，提供十四個 MCP 工具（單店六個、連鎖八個）。
- [mcp_client.py](./mcp_client.py)：stdio 子程序 Client 與通訊診斷。
- [chat.py](./chat.py)：自由輸入、離線功能辨識、真實模型對話與範圍提示。
- [core.py](./core.py)：資料、測試情境、離線示範與事後檢查。
- [llm.py](./llm.py)：System 1 提示詞與單次 Responses API 呼叫。
- [service.py](./service.py)：串接生成、事後驗證及保存。
- [storage.py](./storage.py)：SQLite 紀錄、人工審閱與匯出。
- [docs/demo-script.md](./docs/demo-script.md)：英文展示腳本。
- [pipeline.py](./pipeline.py)、[agents.py](./agents.py)、[review_rules.py](./review_rules.py)、[verify.py](./verify.py)：System 2。
- [chain_ui.py](./chain_ui.py)：連鎖總覽分頁；[review_ui.py](./review_ui.py)：多代理審核分頁。
- [scripts/system2_evaluation.py](./scripts/system2_evaluation.py)：System 1 vs System 2 評估。

## 官方實作參考

- [OpenAI text generation / Responses API](https://developers.openai.com/api/docs/guides/text?lang=python)
- [Streamlit forms](https://docs.streamlit.io/develop/concepts/architecture/forms)
- [MCP Python SDK v2](https://py.sdk.modelcontextprotocol.io/)

## MCP Server 與版本驗證

```bash
./.venv/bin/python mcp_client.py
```

此指令會啟動 Server 子程序、列出工具並實際查詢 P001 庫存；印出 SDK 版本與協商的協定版本。
SDK 版本（2.3.0）與 MCP 協定版本（日期字串）是不同欄位。
Streamlit 對話模式每次請求呼叫 `get_catalog`，並在 JSON 實驗紀錄保存 `mcp_trace`。
頁面資料表快取 30 秒；實際對話每次重新向 Server 取得快照。

可用工具：`get_server_status`、`get_catalog`、`get_inventory`、`get_supplier_quotes`、
`calculate_restock_plan`、`validate_purchase_plan`。全部只讀，不會下單。
計算工具回傳完整補貨所需成本；若 `full_feasible=false`，參考品項不能當作預算內可直接採購的方案。
聊天模型目前讀取 MCP 傳回的完整資料快照，不是由模型自動選擇並呼叫六個工具；其他工具可供外部 MCP Client 使用。

外部 MCP Host 的 stdio 設定範例（請依自己的電腦調整絕對路徑）：

```json
{
  "mcpServers": {
    "stockwise": {
      "command": "/Users/likunyang/AI人工智能增強/smart-procurement/.venv/bin/python",
      "args": ["/Users/likunyang/AI人工智能增強/smart-procurement/mcp_server.py"]
    }
  }
}
```

Server 不需要 OpenAI 金鑰。一般啟動 Streamlit 即可，由 Client 管理 Server 生命週期。
手動執行 `python mcp_server.py` 會等待 stdio 協定輸入，不是網頁服務。

## 期末擴充（已完成）

採購規劃 Agent 提案、審核 Agent 與確定性驗證工具審核、最多修正一次、人工確認與紀錄保存已在 System 2 完成，
詳見 [docs/system2-architecture.md](./docs/system2-architecture.md)。System 1 的失敗證據保留，供前後比較。

## 預算內的多組補貨搭配

輸入「3000塊給我幾個選項讓配搭讓我補庫存」，會針對待補貨商品提供最多三組不同搭配：
多品項搭配、缺貨優先、優先補滿。每組獨立列出品項、數量、來源報價、合計、餘額、
交期與尚未補足的商品；重複或無法採購的組合不會湊數。
可接著輸入「選第二個」「改成2000塊」「改成三天內」「不要黑筆」。

有預算且涉及多項商品時，自動使用此搭配功能；沒有指定商品則以低於安全庫存的商品為範圍。
計算使用十進位金額，遵守最低訂購量與交期，沒有報價不編造價格。
策略是啟發式搭配，並非全域最佳化，也不會實際下單。
離線與模型模式中的可識別搭配請求都走相同的確定性計算；紀錄標為 offline_demo，
不應作為真實 AI 幻覺實驗證據。固定 Test bench 維持原本實驗流程。

## Cloudflare Workers AI

後端支援 Cloudflare Workers AI 的 Chat Completions API，不必經過 OpenAI。
在本機 .env 設定 AI_PROVIDER=cloudflare，填入 CLOUDFLARE_ACCOUNT_ID、
CLOUDFLARE_API_TOKEN，以及 CLOUDFLARE_MODEL（建議 @cf/meta/llama-3.3-70b-instruct-fp8-fast）。
注意：期中使用的 @cf/meta/llama-3.1-8b-instruct-fp8 已被 Cloudflare 下架（HTTP 410），請更新 .env。
可選 PLANNER_MODEL／REVIEWER_MODEL 讓兩個 Agent 使用不同模型。
Token 必須具有該帳號的 Workers AI 使用權限。
填妥後將 PROCUREMENT_MODE 改為 live_llm，重新啟動服務。
換新金鑰後可先執行 `python scripts/check_ai_key.py`：只送一個極小的請求，顯示成功或失敗原因，不會印出金鑰。
原本 OpenAI 設定保留；將 AI_PROVIDER 改回 openai 即可切回。
預算搭配仍使用確定性計算，其他自由文字與固定測試台可呼叫實際模型。
官方設定：https://developers.cloudflare.com/workers-ai/get-started/rest-api/
