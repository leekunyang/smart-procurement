# System 2 live demo — about 4 minutes

Setup: `PROCUREMENT_MODE=live_llm`, `AI_PROVIDER=cloudflare`, `CLOUDFLARE_MODEL=@cf/meta/llama-3.3-70b-instruct-fp8-fast`.
Start with `python -m streamlit run app.py`, choose **English** at the top of the page if the audience needs it, open the
**Chain** tab and press **Clear this conversation** so the history is empty. Each live request takes about 4–9 seconds.

If the network or API fails during the demo, say so, switch to offline mode only for the parts that do not need
a model, and announce that offline answers are rules, not AI output. The replays (2:20–3:20) still show the
recorded errors, but their revisions are then rule-based and must be described that way.

## 0:00–0:40 — The problem

"In October our System 1 made one model call to turn a request into MCP tool arguments. It produced valid JSON with
valid IDs, and still got the meaning wrong: A4 paper became envelopes, 'Taipei' lost one branch, and a follow-up
quietly widened the request to every branch and product. Schema checks cannot catch that."

## 0:40–1:40 — A normal request and a follow-up

Scope: *All 10 branches*. Type:

> 預算五千元、三天內，幫 B001 補滿 A4 紙

Point at the progress lines while it runs: snapshot pinned → planning agent → scope review (rules + review agent)
→ MCP tool → result verification. Then show the status badge, the **understood requirement** card with the
source of each field, and the verified plan (checks n/n).

Type the follow-up:

> 改一百元

"Only the budget changed — marked with ✱. Branch, product, deadline and top-up were kept from the previous requirement."
Optionally: 「再加便利貼」 adds P004 and keeps the rest.

## 1:40–2:20 — It asks instead of guessing

Change the scope to **B001**, type:

> B006 的 A4 紙庫存

"The text and the screen disagree. System 1 is told the screen always wins, so it either uses B001 silently or
replies with generic help. System 2 asks, with three buttons."
Click **Use the branches in my question: B006 …** and show that the requirement now says B006.

Then (scope *All*): 「B001 的筆還有多少？」 → it asks which pen. 「比較 A4 紙和白板筆清潔液的報價」 → it says the cleaner
is not in the catalog instead of quoting whiteboard markers.

## 2:20–3:20 — Correction, step by step (Multi-agent review tab)

Open the **Multi-agent review** tab. Point at the five agent cards: planning agent, rule review, review agent,
controller (at most one revision), result verification.

In the **Review workbench**, choose *Live System 1 output → reviewed by System 2* and keep the default sentence
「比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出」. Press **Run the review**.

1. The box *What System 1 alone answered* shows System 1's answer. With llama-3.3-70b it has listed B001–B007 every
   time we tried (3 of 3), treating New Taipei, Taoyuan and Hsinchu as Taipei.
2. The coloured flow line: System 1 draft → rules: 1 issue → review agent → **Controller: send back 1/1** →
   planner revision → rules ✓ → Controller: go → MCP → result check 3/3.
3. The before/after table: 7 branches → B001, B002, B006, B007.

"Both the mistake and the correction happened just now, on the same sentence."

If System 1 happens to get it right this time, say so, which is itself a point about small samples. Then switch the
source to *Replay a recorded System 1 error*, choose *C09 · follow-up drops branch, product and top-up*, and run it:
three `UNREQUESTED_CHANGE` findings, one revision that keeps B001, P001 and top-up, 16/16 checks.
"The draft was recorded in October; the review and the correction happen live now."

Optional: choose *Paste any draft (JSON)*. The default draft writes A4 paper as P012 (envelopes); the review catches it
whoever wrote the draft.

## 3:20–4:00 — Evidence and honesty

Scroll to **Correction history and statistics** in the same tab: counts per outcome, problem types found by the review,
the records sent back or blocked with before and after, and **Export VERIFICATION_LOG.md**.

Key numbers from the December 6 run (one sample per case): chain cases System 1 14/19, System 2 19/19;
5/5 recorded errors corrected; test bench 6/10 → 8/10, with the two remaining failures blocked rather than shown.
"The review agent alone was wrong 5 times in 13 correct cases; our deterministic rules overruled it. We don't trust
any single model call — including our own reviewer."
