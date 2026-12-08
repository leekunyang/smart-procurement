import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from core import ROOT
from mcp_client import MCPSession
from storage import list_runs

class UITests(unittest.TestCase):
    def setUp(self):
        # UI scenarios must not load the developer's local credentials or mode.
        dotenv_patch = patch("dotenv.load_dotenv")
        dotenv_patch.start()
        self.addCleanup(dotenv_patch.stop)

    def test_chain_scope_planning_and_natural_language_query(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "chain.sqlite"), "PROCUREMENT_MODE": "offline_demo"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.tabs[0].label, "Chain / 連鎖總覽")
            self.assertEqual(app.tabs[3].label, "Test bench / 測試台")
            self.assertEqual(app.tabs[4].label, "Multi-agent review / 多代理審核")
            app.selectbox(key="chain_scope").select("B001").run()
            app.multiselect(key="chain_plan_products").set_value(["P001"])
            app.text_input(key="chain_budget").set_value("1000")
            app.checkbox(key="chain_compare").check()
            next(b for b in app.button if b.label == "產生連鎖補貨建議").click().run()
            self.assertEqual(len(app.exception), 0)
            plan = app.session_state["chain_plan"]
            self.assertEqual([p["request"]["allow_transfers"] for p in plan["plans"]], [True, False])
            for item in plan["plans"]:
                self.assertEqual(item["result"]["branch_ids"], ["B001"])
                self.assertLessEqual(item["result"]["purchase_total"], 1000)
                self.assertEqual(item["verification"]["verdict"], "pass")
            self.assertEqual(list_runs()[0]["case_id"], "CHAIN_FORM")

            # System 2 is the default flow; the on-screen scope is kept when the text names no branch.
            app.text_area(key="chain_question").set_value("A4 紙庫存")
            next(b for b in app.button if b.label == "詢問連鎖助理").click().run()
            self.assertEqual(len(app.exception), 0)
            record = list_runs()[0]
            self.assertEqual(record["case_id"], "CHAIN_S2")
            self.assertEqual(record["status"], "passed")
            self.assertEqual(record["tool"], "get_branch_inventory")
            self.assertEqual(record["tool_result"]["rows"][0]["branch_id"], "B001")
            self.assertEqual(record["verification"]["verdict"], "pass")

            # A text branch that differs from the on-screen scope must be confirmed, not switched silently.
            app.text_area(key="chain_question").set_value("B006 的 A4 紙庫存")
            next(b for b in app.button if b.label == "詢問連鎖助理").click().run()
            record = list_runs()[0]
            self.assertEqual(record["status"], "clarify")
            self.assertIn("UI_SCOPE_CONFLICT", [i["code"] for i in record["clarification"]["issues"]])
            option = next(b for b in app.button if (b.key or "").startswith("chain_opt_") and "B006" in b.label and "B001" not in b.label)
            option.click().run()
            self.assertEqual(len(app.exception), 0)
            record = list_runs()[0]
            self.assertEqual(record["status"], "confirmed")
            self.assertEqual(record["requirement_final"]["branch_ids"], ["B006"])
            self.assertEqual(app.selectbox(key="chain_scope").value, "B006")

            # The confirmed branch remains the effective scope for follow-ups.
            app.text_area(key="chain_question").set_value("那幫我補滿")
            next(b for b in app.button if b.label == "詢問連鎖助理").click().run()
            followup = list_runs()[0]
            self.assertEqual(followup["request"]["ui_branch_scope"], ["B006"])
            self.assertEqual(followup["requirement_final"]["branch_ids"], ["B006"])

            # Starting a new requirement keeps the visible transcript but cuts model context.
            thread_id = app.session_state["chain_active_thread"]
            app.button(key=f"chain_new_requirement_{thread_id}").click().run()
            app.text_area(key="chain_question").set_value("改一百元")
            next(b for b in app.button if b.label == "詢問連鎖助理").click().run()
            fresh = list_runs()[0]
            self.assertIsNone(fresh["request"]["previous_requirement"])
            self.assertEqual(fresh["request"]["history"], [])

            # System 1 stays available as the comparison baseline, with its own history.
            app.radio(key="chain_flow").set_value("system1").run()
            app.text_area(key="chain_question").set_value("A4 紙庫存")
            next(b for b in app.button if b.label == "詢問連鎖助理").click().run()
            self.assertEqual(len(app.exception), 0)
            record = list_runs()[0]
            self.assertEqual(record["case_id"], "CHAIN_CHAT")
            self.assertEqual(record["resolved_tool"], "get_branch_inventory")
            system1_b001 = app.session_state["chain_active_thread"]
            app.selectbox(key="chain_scope").select("B002").run()
            active = next(t for t in app.session_state["chain_threads"]
                          if t["id"] == app.session_state["chain_active_thread"])
            self.assertEqual((active["scope"], active["flow"], active["history"]), ("B002", "system1", []))
            self.assertNotEqual(system1_b001, active["id"])
            self.assertRegex(active["title"], r"^B002 \d{4}/\d{1,2}/\d{1,2} \d{2}:\d{2}$")

            # Reopening a history item restores its independent conversation; deleting it removes only that thread.
            confirmed_system2 = next(t for t in app.session_state["chain_threads"]
                                     if t["scope"] == "B006" and t["flow"] == "system2")
            app.sidebar.button(key=f"chain_thread_{confirmed_system2['id']}").click().run()
            restored = next(t for t in app.session_state["chain_threads"]
                            if t["id"] == app.session_state["chain_active_thread"])
            self.assertEqual(restored["id"], confirmed_system2["id"])
            self.assertEqual(len(restored["history"]), 5)
            app.sidebar.button(key=f"delete_chain_thread_{restored['id']}").click().run()
            self.assertFalse(any(t["id"] == restored["id"] for t in app.session_state["chain_threads"]))
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any("不會影響上方「詢問連鎖助理」" in c.value for c in app.caption))

    def test_failed_plan_verification_is_diagnostic_only(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "failed-plan.sqlite"), "PROCUREMENT_MODE": "offline_demo"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            app.selectbox(key="chain_scope").select("B001").run()
            app.multiselect(key="chain_plan_products").set_value(["P001"])

            original_call = MCPSession.call

            def fail_verification(session, tool, args=None):
                result, trace = original_call(session, tool, args)
                if tool == "verify_chain_result":
                    checks = [dict(check) for check in result["checks"]]
                    checks[0]["ok"] = False
                    result = {**result, "verdict": "fail", "checks": checks, "failed": [checks[0]]}
                return result, trace

            with patch.object(MCPSession, "call", new=fail_verification):
                next(button for button in app.button if button.label == "產生連鎖補貨建議").click().run()

            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.session_state["chain_plan"]["plans"][0]["verification"]["verdict"], "fail")
            self.assertTrue(any("驗證未通過的方案不會作為建議" in warning.value for warning in app.warning))
            self.assertTrue(any("驗證失敗候選方案" in expander.label for expander in app.expander))
            self.assertFalse(any(button.label == "下載建議 JSON" for button in app.button))
            self.assertFalse(any(button.label == "下載調貨與採購明細 CSV" for button in app.button))

    def test_review_module_reviews_any_draft_and_keeps_history(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "review.sqlite"), "PROCUREMENT_MODE": "offline_demo"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
            self.assertEqual(app.tabs[3].label, "Test bench / 測試台")
            self.assertEqual(app.tabs[4].label, "Multi-agent review / 多代理審核")
            self.assertEqual(len(app.exception), 0)

            # Recorded System 1 error: replayed, sent back once, corrected and verified.
            app.radio(key="review_source").set_value("recorded").run()
            app.selectbox(key="review_replay_case").select("C02-1206").run()
            app.button(key="review_run").click().run()
            self.assertEqual(len(app.exception), 0)
            record = list_runs()[0]
            self.assertEqual(record["source"], "replay")
            self.assertEqual(record["status"], "corrected")
            self.assertEqual(record["requirement_initial"]["branch_ids"], ["B001", "B002", "B003", "B004", "B005", "B006", "B007"])
            self.assertEqual(record["requirement_final"]["branch_ids"], ["B001", "B002", "B006", "B007"])
            self.assertTrue(any("控制器：退回修正" in m.value for m in app.markdown))

            # A hand-written draft is reviewed the same way; the default is the October A4 → envelopes error.
            app.radio(key="review_source").set_value("manual").run()
            app.button(key="review_run").click().run()
            self.assertEqual(len(app.exception), 0)
            record = list_runs()[0]
            self.assertEqual(record["source"], "manual_draft")
            self.assertEqual(record["requirement_initial"]["product_ids"], ["P012"])
            self.assertEqual(record["requirement_final"]["product_ids"], ["P001"])

            # An invalid previous requirement is refused before anything runs.
            count = len(list_runs())
            app.text_area(key="review_previous_manual").set_value("{not json")
            app.button(key="review_run").click().run()
            self.assertEqual(len(list_runs()), count)
            self.assertTrue(any("上一輪需求不是有效的 JSON 需求" in e.value for e in app.error))
            app.text_area(key="review_previous_manual").set_value("")

            # System 1 answers first, then its own output is the draft System 2 reviews.
            app.radio(key="review_source").set_value("system1").run()
            app.button(key="review_run").click().run()
            self.assertEqual(len(app.exception), 0)
            latest, s1 = list_runs()[0], list_runs()[1]
            self.assertEqual(s1["case_id"], "CHAIN_CHAT")
            self.assertEqual(latest["case_id"], "CHAIN_S2")
            self.assertEqual(latest["request"]["replay"]["kind"], "system1_live")
            self.assertEqual(latest["steps"][0]["raw_output"], s1["raw_response"])

            # The single-store revision needs the live model; offline it says so and records nothing.
            count = len(list_runs())
            app.radio(key="review_source").set_value("bench").run()
            app.button(key="review_bench_run").click().run()
            self.assertEqual(len(list_runs()), count)
            self.assertTrue(app.warning)

            # History: statistics, filter and export of the reviewed records.
            corrected = sum(r.get("case_id") == "CHAIN_S2" and r["status"] == "corrected" for r in list_runs())
            self.assertGreaterEqual(corrected, 2)
            self.assertTrue(any(m.label == "退回後修正通過" and m.value == str(corrected) for m in app.metric))
            app.selectbox(key="review_history_source").select("manual_draft").run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any(m.label == "審核次數" and m.value == "1" for m in app.metric))
            app.radio(key="chain_lang").set_value("English").run()
            self.assertEqual(len(app.exception), 0)

    def test_free_text_suggestions_history_scope_and_reset(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "ui.sqlite"), "PROCUREMENT_MODE": "offline_demo"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.number_input), 0)
            self.assertGreaterEqual(len(app.sidebar.button), 1)
            self.assertFalse(any("使用說明" in tab.label for tab in app.tabs))
            self.assertFalse(any("API key" in field.label for field in app.text_input))
            app.button(key="suggestion_0").click().run()
            self.assertEqual(app.text_area(key="chat_draft").value, "A4 紙還有多少庫存？")
            next(b for b in app.button if b.label == "送出").click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(list_runs()[0]["chat_answer"]["intent"], "inventory")
            self.assertEqual(list_runs()[0]["request"]["text"], "A4 紙還有多少庫存？")
            self.assertEqual(app.text_area(key="chat_draft").value, "")
            app.text_area(key="chat_draft").set_value("今天台北天氣如何？")
            next(b for b in app.button if b.label == "送出").click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(list_runs()[0]["chat_answer"]["intent"], "out_of_scope")
            self.assertEqual(list_runs()[0]["request"]["text"], "今天台北天氣如何？")
            self.assertFalse(any("請先輸入問題" in w.value for w in app.warning))
            next(b for b in app.button if b.label == "送出").click().run()
            self.assertEqual(len(list_runs()), 2)
            self.assertTrue(any("請先輸入問題" in w.value for w in app.warning))
            self.assertEqual(len(app.chat_message), 4)
            app.button(key="new_chat").click().run()
            self.assertEqual(len(app.chat_message), 0)
            self.assertEqual(len(list_runs()), 2)

    def test_missing_live_settings_do_not_call_api(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "ui.sqlite"), "OPENAI_API_KEY": "", "OPENAI_MODEL": "", "PROCUREMENT_MODE": "live_llm"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
            app.text_area(key="chat_draft").set_value("A4 紙的庫存")
            with patch("chat.call_model") as call:
                next(b for b in app.button if b.label == "送出").click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertFalse(call.called)
            self.assertEqual(len(list_runs()), 0)
            self.assertEqual(app.text_area(key="chat_draft").value, "A4 紙的庫存")

if __name__ == "__main__":
    unittest.main()
