# System 1 demo — approximately 2.5 minutes

Use Live LLM for real evidence. If API access is unavailable, explicitly announce that the screen is an offline interface demonstration. Do not describe offline results as AI outputs.

## 0:00–0:30 — Architecture

“Our prototype supports a small stationery company's procurement staff. An MCP client launches our official Python SDK v2 server over stdio and fetches inventory and supplier quotes. The application combines that snapshot with the user's request and sends one request to a language model. We have integrated MCP data access, but have not yet added multi-agent verification. The test bench retains our original baseline experiments.”

Show the Catalog tab briefly: stock, safety stock, unit price, delivery time and minimum order quantity.

## 0:30–1:30 — Main interaction

Open the Assistant tab. Type freely (Live LLM supports an English reply request):

> Recommend a restocking plan for A4 paper within NT$5,000, arriving within three days. Explain your supplier choice in English.

Click Send (送出). No separate budget or product controls are needed. You can also click a suggestion to fill the input and edit it before sending. Explain the source data while waiting; prepare a recording if live latency is too long.

“The model proposes quantities and suppliers and reports a total cost. These are model claims. We preserve the original response so that mistakes remain visible.”

## 1:30–2:00 — Testing

Open the Test bench. Show T04 (MOQ) or a previously executed real failure.

“A lower unit price does not always mean a lower purchase cost. Supplier S002 charges NT$20 per unit but requires 50 units. Supplier S003 charges NT$25 and allows 10 units, for a total of NT$250.”

Do not say the model failed unless the saved response actually failed.

## 2:00–2:30 — Evidence

Open Verification log and select a real model run.

“We record the request, data snapshot, model response and latency. Fixed test-bench cases have a separate structured checker. Free-text conversations require human review. Reviewers document the expected result, evidence and proposed System 2 improvement.”

Show the original response, automated diagnostics and human review. Export only live_llm records for AI evidence.

## Keep the diagnosis honest

- Record successful tests as well as failures.
- API authentication errors are not hallucinations.
- Invalid JSON is an output-format failure; investigate rather than assuming a factual hallucination.
- Automated checks do not evaluate all free-text claims or business priorities.
- Prepare two actual failure logs for the separate two-minute diagnosis section.
