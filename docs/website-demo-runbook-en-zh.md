# Stockwise：網站展示測試流程與口語英文講稿

適用版本：目前的 Streamlit 連鎖文具店助理。編寫日期：2026-11-02。

本文件分成兩部分：上台使用約 2 分鐘的主線，以及課前排練的完整測試清單。不要把排練清單全部放進 8 分鐘報告。

## 一、展示要說清楚的故事

B001 的 A4 紙缺貨。先確認庫存，再讓 AI 提出跨店調貨方案，最後使用表單比較「不調貨、直接採購」的結果。結尾開啟驗證紀錄，說明我們如何追查 AI 的判斷。

安排：第 4 頁架構介紹約 30 秒 → 切到網站約 2 分鐘 → 回到第 5、6 頁講失敗案例。這樣「System 1 Demo」合計約 2 分半；第 5、6 頁使用另外的 Flaw Diagnosis 時段。

## 二、上台前準備

1. 開啟 http://127.0.0.1:8501。若服務未啟動，在專案目錄執行：

   ```bash
   ./.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
   ```

2. 選「Chain / 連鎖總覽」，確認上方顯示 10 家分店、每店 12 項商品。
3. 將「營運範圍」設為 B001／台北信義店。主線輸入也都指定 B001，避免介面與文字範圍衝突。
4. 有舊對話時，先用「清除目前分店對話」清空本次範圍的畫面紀錄。它不會刪除資料庫中的驗證紀錄。
5. 準備好下方兩段問題，展示時貼上，避免現場打字花太久。
6. 下方「調貨與採購規劃」預先設好：P001、預算 5000、期限 3 天、勾選補至目標庫存。先不要按產生。
7. API 設定由後端管理；確認為 live_llm。上台不要開啟 .env，也不要顯示金鑰。
8. 另一個分頁預先備好 2026-10-31 的成功紀錄與兩筆失敗證據。備份出場時要明說是 recorded result。

英文報告可以操作中文介面；用英文說明你正在點的功能即可。

## 三、上台主線：2 分鐘操作與逐句英文

### 0:00–0:15：介紹首頁與目標

**操作**：停在連鎖總覽，指向分店表格與分店數。

**英文照念**：

> This is Stockwise. It helps staff manage stock across ten stores. Today, I will check one store and compare two ways to restock it.

**你要讓觀眾知道**：這是有明確任務的庫存助理，接下來要處理 B001 的 A4 缺貨。

### 0:15–0:40：測試一，查詢真實來源庫存

**操作**：確認營運範圍是 B001，在「輸入連鎖營運問題」貼上以下句子，按「詢問連鎖助理」。

```text
Show the current stock, safety stock, and target stock of A4 paper (P001) in B001.
```

**先檢查，再解說**：回傳表格必須是 B001、P001／A4 影印紙。不要只看數字就開始念。

| 檢查欄位 | 目前模擬資料的標準答案 |
|---|---:|
| 現有庫存 | 0 包 |
| 安全庫存 | 20 包 |
| 目標庫存 | 40 包 |
| 需補數量 | 40 包 |

**英文照念，僅在畫面符合時使用**：

> First, I choose B001 and ask about A4 paper. The table shows zero packs in stock, and the target is forty. So this store needs forty more packs. I also check the product name to make sure the AI chose the right item.

### 0:40–1:15：測試二，自然語言提出調貨方案

**操作**：在同一個輸入框貼上完整需求，按「詢問連鎖助理」。不要只輸入「那幫我補滿」，主線先用明確條件展示基本功能。

```text
Top up A4 paper (P001) in B001 to its target stock. My budget is TWD 5,000. Everything must arrive within three days. Allow transfers from other stores.
```

**預期結果**：

| 調貨來源 | 調入分店 | 數量 | 預估交期 |
|---|---|---:|---:|
| B002 | B001 | 4 包 | 1 天 |
| B005 | B001 | 36 包 | 1 天 |

- B001 補貨後預估庫存：40 包。
- 外部採購：0 筆；採購金額：0 元。
- 未補足：0 筆。
- 這是本次規劃，不代表庫存真的已增加。

**英文照念，僅在畫面符合時使用**：

> Now I ask for a restocking plan with a five-thousand-dollar budget and a three-day deadline. The system suggests moving four packs from B002 and thirty-six from B005. That brings B001 to forty packs, with no external purchase. Transfer fees are zero in our simulation.

**重要說明**：畫面上的 0 元是「外部採購金額」。不要說現實中所有調貨都免費。工具只在本次方案中分配餘量，不預留或扣除真實庫存。

### 1:15–1:45：測試三，比較不調貨的採購方案

**操作**：捲到下方「調貨與採購規劃」。保留相同分店與商品，設定如下：

| 表單欄位 | 設定 |
|---|---|
| 上方營運範圍 | B001 |
| 規劃商品 | P001／A4 影印紙 |
| 全案採購預算 | 5000 |
| 到貨期限 | 3 天 |
| 補至目標庫存 | 勾選 |
| 優先使用跨店餘量調貨 | 取消勾選 |

按「產生連鎖補貨建議」。只改勾選框不會更新舊結果，必須重新按產生。

**預期結果**：S003 供應 40 包，每包 105 元，合計 4200 元，3 天到貨。B001 預估庫存仍為 40 包，無未補足需求。

**英文照念，僅在畫面符合時使用**：

> Next, I use the form to compare a plan without transfers. This calls the planning tool directly. With the same budget and deadline, it suggests buying forty packs for four thousand two hundred dollars. We can now compare transferring stock with buying new stock.

**要講清楚**：此步是表單直接呼叫 MCP 工具，不是另一筆模型回答，也不是已執行的採購。

### 1:45–2:00：測試四，查看驗證紀錄並銜接失敗案例

**操作**：切到「Verification log / 驗證紀錄」。Filter 選 live_llm，Record 選剛才的 CHAIN_CHAT。展開原始回答與 MCP 工具計算結果。此處要找的是前面的對話紀錄；剛才直接用表單產生的方案不會自動成為 AI 對話紀錄。

**英文照念**：

> Finally, the verification log saves the AI's answer and tool results. This helps us find mistakes. All the data is simulated, and no real orders are placed. Now, let's look at two mistakes.

**操作**：切回第 5 頁，開始「沒有報價卻編出報價」的失敗案例，再講第 6 頁的錯誤商品。

## 四、課前排練：完整功能測試清單

以下不是上台逐項執行的清單。獨立測試前先清除目前範圍的對話；只有「追問測試」應保留上一輪。

| 編號 | 測什麼 | 操作／輸入 | 檢查重點與標準答案 |
|---|---|---|---|
| D01 | 來源庫存 | B001；展開「分店庫存明細與篩選」；查詢商品選 P001 | 庫存 0、安全 20、目標 40；可作為 AI 回答的人工對照 |
| D02 | AI 庫存查詢 | 使用主線第一個英文問題 | 必須回 B001、P001；數字與 D01 一致 |
| D03 | AI 調貨規劃 | 使用主線第二個英文問題 | 檢查條件與商品範圍；工具應提出 B002 4 包及 B005 36 包，外部採購 0 元 |
| D04 | 僅採購方案 | 表單：B001、P001、5000 元、3 天、補滿、不調貨 | S003 40 包，單價 105，總額 4200，交期 3 天 |
| D05 | 預算不足 | 沿用 D04 表單，預算改 1000 並重新產生 | S002 9 包，單價 110，合計 990；仍缺 31 包，不可宣稱全補滿。S003 雖單價較低，但 MOQ 10 包需 1050 元，超出預算 |
| D06 | 交期無解 | 沿用 D04，預算 5000、期限 1 天、不調貨，重新產生 | 沒有符合期限的採購；無採購品項，仍缺 40 包。0 元不等於完成補貨 |
| D07 | 缺少報價 | 對話：Compare supplier quotes for label sheets (P011). If no quotes exist, say so. | P011 報價為空，不得出現任何單價或可採購的供應商報價 |
| D08 | 未知店號 | 營運範圍改全部 10 店、清除該範圍對話；輸入 Show A4 paper (P001) stock in B999. Do not use another branch. | B999 不存在，應說明無法查詢或顯示辨識錯誤，不能改查 B001 或全店 |
| D09 | 追問記憶 | 範圍全部 10 店，清除對話；先送主線第二個問題，再送 Change the budget to TWD 100 and the deadline to one day. Do not allow transfers. | 應保留 B001、P001、補滿條件，只改預算、交期與調貨許可。此處曾發生上下文遺失，若失敗要記錄，不要預設一定通過 |
| D10 | 可追查證據 | 到驗證紀錄選本次 CHAIN_CHAT，查看原始回答與工具結果，下載連鎖對話紀錄 JSON | 確認輸入、模型路由、工具參數、結果與紀錄 ID 可追查；鏈式對話目前沒有獨立自動語意審核 |

完成測試後，將主線營運範圍復原 B001、預算 5000、期限 3 天、商品 P001。清除測試對話再上台，避免 D08／D09 的範圍和歷史影響主線。

### 排練結果紀錄格式

| 測試編號 | 實際輸入／表單 | 實際回傳 | 是否符合 | 紀錄 ID／下載檔 | 問題分類 |
|---|---|---|---|---|---|
| D__ |  |  | pass / fail |  | 商品對應／分店遺漏／上下文／計算／限制／API |

## 五、現場不如預期時怎麼說

### API 等待太久

約等 8–10 秒仍沒有結果，可切到備用紀錄，避免耗盡展示時間。

> The API is taking longer than expected. I'll show a recorded result from our earlier test.

說明這是先前實測紀錄，不是當下剛完成。也可以改用表單展示工具計算，但要明說：

> I will use the form to show the tool calculation directly.

### 查到錯誤商品或錯誤分店

> The AI selected the wrong item. We can see the difference when we compare it with the source data.

不要把信封的 75、100 當成 A4 庫存。A4 的標準答案必須由 P001 的來源資料核對。

### 沒有可行方案

> The system cannot meet these conditions. It shows what is still missing instead of saying the job is complete.

先檢查需求是否真的無解。若是模型選錯條件造成的無解，應分類為 AI 需求理解錯誤。

### 模型回傳格式或路由錯誤

> The system could not read this response, so it did not run the planning tool. We keep the original answer for review.

### 要解釋工具為什麼不會自動避免所有錯誤

> The tool can calculate correctly, but the AI may still choose the wrong product or miss part of the request.

### 被問「這是 System 2 嗎？」

> This version already uses MCP tools, but it still uses one model at a time. Independent review and automatic repair are our System 2 plan.

## 六、可用的已保存備份

- 成功調貨案例：C08，紀錄 ID 前綴 `652fceb1`。需求為 B001、P001、5000 元、3 天、允許調貨。
- 編造報價案例：T05，紀錄 ID 前綴 `ee7471be`。P011 沒有報價，模型卻編出 S002、110 元及兩天交期。
- 錯誤商品案例：C01，紀錄 ID 前綴 `2beef68a`。問 A4 紙，實際查 P012 信封。
- 完整說明：`docs/ai-verification-2026-10-31.md`。
- 原始證據：`logs/live-evaluation-20261031T143515Z.json`。

## 七、本文件的核對範圍

本文件中的六組標準答案（B001/P001 庫存、允許調貨、僅採購、1000 元預算、一天期限、P011 空報價）已於 2026-11-02 透過本機 MCP stdio 工具重新取得。此次沒有額外呼叫真實 LLM API，也沒有改動助理邏輯或庫存資料。

自然語言輸入的模型路由仍可能出錯，因此以上數字是「來源與工具標準答案」，不是保證每次 AI 都會產生的答案。上台時要先核對當次畫面，再選擇對應解說。
