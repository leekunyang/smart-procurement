import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from core import ROOT
from storage import list_runs

class UITests(unittest.TestCase):
    def setUp(self):
        # UI scenarios must not load the developer's local credentials or mode.
        dotenv_patch = patch("dotenv.load_dotenv")
        dotenv_patch.start()
        self.addCleanup(dotenv_patch.stop)

    def test_chain_scope_planning_and_natural_language_query(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "chain.sqlite"), "PROCUREMENT_MODE": "offline_demo"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(app.tabs[0].label, "Chain / 連鎖總覽")
            app.selectbox(key="chain_scope").select("B001").run()
            app.multiselect(key="chain_plan_products").set_value(["P001"])
            app.text_input(key="chain_budget").set_value("1000")
            next(b for b in app.button if b.label == "產生連鎖補貨建議").click().run()
            self.assertEqual(len(app.exception), 0)
            plan = app.session_state["chain_plan"]
            self.assertEqual(plan["result"]["branch_ids"], ["B001"])
            self.assertLessEqual(plan["result"]["purchase_total"], 1000)
            app.text_area(key="chain_question").set_value("A4 紙庫存")
            next(b for b in app.button if b.label == "詢問連鎖助理").click().run()
            self.assertEqual(len(app.exception), 0)
            record = list_runs()[0]
            self.assertEqual(record["case_id"], "CHAIN_CHAT")
            self.assertEqual(record["resolved_tool"], "get_branch_inventory")
            self.assertEqual(record["tool_result"]["rows"][0]["branch_id"], "B001")
            app.selectbox(key="chain_scope").select("B002").run()
            self.assertEqual(app.session_state["chain_histories"]["B002"], [])

    def test_free_text_suggestions_history_scope_and_reset(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp) / "ui.sqlite"), "PROCUREMENT_MODE": "offline_demo"}):
            app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.number_input), 0)
            self.assertEqual(len(app.sidebar), 0)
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
