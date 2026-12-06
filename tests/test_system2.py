"""System 2: grounding, scope review, result verification, the multi-agent controller and the bench revision."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from mcp import Client

import agents
from chain import compare_quotes, inventory, load_chain, plan_restock
from core import CASES, case_inputs, offline_response
from entities import ground
from mcp_client import MCPConnectionError
from mcp_server import mcp
from pipeline import run_system2
from review_rules import review_scope
from service import run_experiment_system2
from storage import export_system2_markdown, list_runs
from verify import verify_result

RESTOCK = {"action": "restock", "branch_ids": ["B001"], "product_ids": ["P001"], "budget": 5000.0,
           "deadline_days": 3, "fill_target": True, "allow_transfers": True}


def requirement(**fields):
    base = {"action": "inventory", "branch_ids": None, "product_ids": None, "budget": None,
            "deadline_days": 7, "fill_target": False, "allow_transfers": True}
    return {**base, **fields}


def reply(raw, status="completed"):
    error = {"message": "HTTP 401 invalid key"} if status == "api_error" else None
    return {"raw_response": raw, "latency_seconds": 0.01,
            "metadata": {"response_status": status, "requested_model": "fake", "returned_model": "fake",
                         "error": error, "parameters": {}}}


class FakeModel:
    """Stands in for llm.call_model: planner and reviewer replies come from separate queues."""

    def __init__(self, planner, reviewer=()):
        self.planner, self.reviewer = list(planner), list(reviewer)
        self.calls = []

    def __call__(self, api_key, model, catalog, payload, instructions=None):
        role = "reviewer" if instructions == agents.REVIEWER_PROMPT else "planner"
        self.calls.append((role, payload))
        queue = self.reviewer if role == "reviewer" else self.planner
        item = queue.pop(0) if queue else json.dumps({"verdict": "pass", "issues": []})
        return item if isinstance(item, dict) else reply(item)


def plan_json(mode="new", **fields):
    return json.dumps({"mode": mode, "requirement": requirement(**fields), "evidence": {}})


class TempLog(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(temp.name) / "s2.sqlite"),
                                      "PLANNER_MODEL": "", "REVIEWER_MODEL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.data = load_chain()


class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.data = load_chain()

    def g(self, text):
        return ground(text, self.data)

    def test_city_sets_include_every_branch_of_each_city(self):
        g = self.g("比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出")
        self.assertEqual(g["branches"]["included"], ["B001", "B002", "B006", "B007"])
        self.assertEqual(g["products"]["included"], ["P001"])

    def test_exclusion_ids_next_to_chinese_and_english_cities(self):
        self.assertEqual(self.g("除了高雄以外的分店，A4紙低庫存")["branches"]["excluded"], ["B010"])
        self.assertEqual(self.g("比較B001和B006的A4紙")["branches"]["included"], ["B001", "B006"])
        self.assertEqual(self.g("Stock of A4 paper in Taipei and Kaohsiung")["branches"]["included"], ["B001", "B002", "B010"])

    def test_ambiguous_and_unknown_products_are_not_guessed(self):
        g = self.g("B001和B006的筆")
        self.assertEqual(g["products"]["included"], [])
        self.assertEqual(g["products"]["ambiguous"][0]["candidates"], ["P002", "P003", "P009"])
        self.assertEqual(self.g("3D列印筆庫存")["products"]["unknown_terms"], ["3D列印筆"])
        # A known name inside a longer item name is a different item, not the known product.
        g = self.g("比較 A4 紙和白板筆清潔液的供應商報價")
        self.assertEqual((g["products"]["included"], g["products"]["unknown_terms"]), (["P001"], ["白板筆清潔液"]))
        self.assertEqual(self.g("膠帶台北店")["branches"]["included"], ["B001", "B002"])

    def test_conditions_in_chinese_numbers(self):
        g = self.g("預算五千元、三天內，幫 B001 補滿 A4 紙")
        self.assertEqual((g["budget"]["value"], g["deadline"]["value"], g["fill_target"]), (5000.0, 3, True))
        self.assertEqual(self.g("改一百元")["budget"]["value"], 100.0)
        self.assertFalse(self.g("改成預算一百元、一天內，而且不要調貨")["allow_transfers"])


class ScopeReviewTests(unittest.TestCase):
    def setUp(self):
        self.data = load_chain()

    def codes(self, result):
        return [i["code"] for i in result["issues"]]

    def test_valid_but_wrong_product_id_is_caught(self):
        r = review_scope("比較 B001 和 B006 的 A4 紙庫存",
                         requirement(branch_ids=["B001", "B006"], product_ids=["P012"]), None, None, self.data)
        self.assertEqual(r["verdict"], "revise")
        self.assertIn("PRODUCT_MISMATCH", self.codes(r))
        self.assertEqual(r["suggestion"]["product_ids"], ["P001"])

    def test_followup_must_keep_conditions_it_does_not_mention(self):
        r = review_scope("改一百元", {**RESTOCK, "branch_ids": None, "budget": 100}, RESTOCK, None, self.data, "update")
        self.assertEqual(self.codes(r), ["UNREQUESTED_CHANGE"])
        self.assertEqual(r["suggestion"], {**RESTOCK, "budget": 100.0})
        ok = review_scope("改一百元", {**RESTOCK, "budget": 100}, RESTOCK, None, self.data, "update")
        self.assertEqual(ok["verdict"], "pass")

    def test_text_branch_against_screen_scope_asks_the_user(self):
        r = review_scope("B006 的 A4 紙庫存", requirement(branch_ids=["B006"], product_ids=["P001"]),
                         None, ["B001"], self.data)
        self.assertEqual(r["verdict"], "clarify")
        conflict = next(i for i in r["issues"] if i["code"] == "UI_SCOPE_CONFLICT")
        self.assertEqual([o["id"] for o in conflict["options"]], ["ui", "text", "both"])

    def test_city_set_omission_is_caught(self):
        r = review_scope("比較台北所有分店與台中所有分店的 A4 紙庫存",
                         requirement(branch_ids=["B001", "B006", "B007"], product_ids=["P001"]), None, None, self.data)
        issue = next(i for i in r["issues"] if i["code"] == "BRANCH_MISMATCH")
        self.assertIn("B002", json.dumps(issue))


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.data = load_chain()
        self.args = {"branch_ids": ["B001"], "product_ids": ["P001"], "budget": 1000, "deadline_days": 7,
                     "fill_target": True, "allow_transfers": False}
        self.plan = plan_restock(**self.args, data=self.data)

    def failed(self, tool, args, result):
        return {c["id"] for c in verify_result(tool, args, result, self.data)["failed"]}

    def test_real_results_pass(self):
        self.assertEqual(verify_result("plan_chain_restock", self.args, self.plan, self.data)["verdict"], "pass")
        inv_args = {"branch_ids": ["B001", "B006"], "product_ids": ["P001"]}
        self.assertEqual(self.failed("get_branch_inventory", inv_args, inventory(**inv_args, data=self.data)), set())
        quote_args = {"product_ids": ["P001", "P011"], "deadline_days": 7}
        self.assertEqual(self.failed("compare_supplier_quotes", quote_args, compare_quotes(**quote_args, data=self.data)), set())

    def test_tampered_plans_fail(self):
        self.assertTrue(self.plan["purchases"], "fixture needs a purchase line")
        tampered = copy.deepcopy(self.plan)
        tampered["purchases"][0]["unit_price"] = tampered["purchases"][0]["unit_price"] / 2
        self.assertIn("quotes", self.failed("plan_chain_restock", self.args, tampered))
        tampered = copy.deepcopy(self.plan)
        tampered["purchase_total"] = tampered["purchase_total"] + 1
        self.assertIn("total", self.failed("plan_chain_restock", self.args, tampered))
        self.assertIn("transfer_permission", self.failed(
            "plan_chain_restock", self.args,
            {**self.plan, "transfers": [{"from_branch": "B002", "to_branch": "B001", "product_id": "P001",
                                         "quantity": 1, "lead_days": 1}]}))
        self.assertIn("data_version", self.failed("plan_chain_restock", self.args, {**self.plan, "data_sha256": "0" * 64}))

    def test_inventory_missing_a_branch_fails(self):
        args = {"branch_ids": ["B001", "B002", "B006", "B007"], "product_ids": ["P001"]}
        partial = inventory(["B001", "B006", "B007"], ["P001"], data=self.data)
        self.assertIn("scope", self.failed("get_branch_inventory", args, partial))


class DataVersionTests(unittest.IsolatedAsyncioTestCase):
    async def test_pinned_snapshot_rejects_another_version(self):
        async with Client(mcp) as client:
            result = await client.call_tool("get_branch_inventory", {"branch_ids": ["B001"], "expected_data_sha256": "0" * 64})
            self.assertTrue(result.is_error)
            self.assertIn("DATA_VERSION_MISMATCH", result.content[0].text)
            sha = load_chain()["data_sha256"]
            ok = await client.call_tool("get_branch_inventory", {"branch_ids": ["B001"], "expected_data_sha256": sha})
            self.assertFalse(ok.is_error)


class OfflinePipelineTests(TempLog):
    def test_followup_changes_only_the_mentioned_field(self):
        first = run_system2("預算五千元、三天內，幫 B001 補滿 A4 紙", "offline_demo")
        self.assertEqual(first["status"], "passed")
        self.assertEqual(first["requirement_final"], RESTOCK)
        second = run_system2("改一百元", "offline_demo", previous=first["requirement_final"])
        self.assertEqual(second["status"], "passed")
        self.assertEqual(second["requirement_final"], {**RESTOCK, "budget": 100.0})
        self.assertEqual(second["changed_fields"], ["budget"])
        self.assertEqual(second["verification"]["verdict"], "pass")
        third = run_system2("再加便利貼", "offline_demo", previous=second["requirement_final"])
        self.assertEqual(third["requirement_final"]["product_ids"], ["P001", "P004"])
        self.assertEqual(third["changed_fields"], ["product_ids"])

    def test_ui_conflict_then_user_choice(self):
        record = run_system2("B006 的 A4 紙庫存", "offline_demo", ui_scope=["B001"])
        self.assertEqual(record["status"], "clarify")
        self.assertIsNone(record["tool"])
        option = next(o for o in record["clarification"]["options"] if o["id"] == "both")
        chosen = run_system2("B006 的 A4 紙庫存", "offline_demo", ui_scope=["B001"],
                             choice={"requirement": option["requirement"], "option_id": "both"})
        self.assertEqual(chosen["status"], "confirmed")
        self.assertEqual(chosen["source"], "user_confirmed")
        self.assertEqual({r["branch_id"] for r in chosen["tool_result"]["rows"]}, {"B001", "B006"})

    def test_multi_product_quotes_report_missing_quotes(self):
        record = run_system2("比較 A4 紙和標籤紙的供應商報價", "offline_demo")
        self.assertEqual(record["tool"], "compare_supplier_quotes")
        self.assertIn("P011", record["tool_result"]["missing_quotes"])
        self.assertEqual(record["verification"]["verdict"], "pass")

    def test_replay_of_recorded_error_is_corrected_once(self):
        cases = json.loads((Path(__file__).parents[1] / "data" / "system1_replays.json").read_text(encoding="utf-8"))["cases"]
        for case in cases:
            with self.subTest(case=case["id"]):
                record = run_system2(case["text"], "offline_demo", previous=case["previous"],
                                     replay={"raw": case["raw"], "label": case["id"], "model": case["model"]})
                self.assertEqual(record["source"], "replay")
                self.assertEqual(record["status"], "corrected")
                self.assertEqual(record["revisions"], 1)
                self.assertNotEqual(record["requirement_initial"], record["requirement_final"])
                self.assertEqual(record["verification"]["verdict"], "pass")
        log = export_system2_markdown(list_runs())
        self.assertIn("Recorded System 1 draft (replayed", log)
        self.assertIn("````", log)  # the recorded output contains ``` fences of its own

    def test_any_draft_can_be_reviewed_and_its_origin_is_labelled(self):
        # A hand-written draft goes through the same review and correction as the planner's own draft.
        draft = json.dumps({"action": "inventory", "branch_ids": ["B001", "B006"], "product_ids": ["P012"]})
        record = run_system2("比較 B001 和 B006 的 A4 紙庫存", "offline_demo",
                             replay={"raw": draft, "label": "manual", "kind": "manual", "model": "hand-written draft"})
        self.assertEqual(record["source"], "manual_draft")
        self.assertEqual(record["steps"][0]["draft_kind"], "manual")
        self.assertEqual(record["metadata"]["response_status"], "manual")
        self.assertEqual(record["status"], "corrected")
        self.assertEqual(record["requirement_final"]["product_ids"], ["P001"])
        self.assertIn("PRODUCT_MISMATCH", [i["code"] for s in record["steps"] if s.get("agent") == "rules" for i in s.get("issues", [])])
        # A live System 1 draft keeps the run's own mode as its source: it was generated in this run.
        live = run_system2("A4 紙庫存", "offline_demo",
                           replay={"raw": json.dumps({"action": "inventory", "branch_ids": None, "product_ids": ["P001"]}),
                                   "label": "S1", "kind": "system1_live", "model": "chain-rules"})
        self.assertEqual(live["source"], "offline_demo")
        self.assertEqual(live["status"], "passed")
        log = export_system2_markdown(list_runs())
        self.assertIn("Hand-written draft (entered by a person", log)
        self.assertIn("System 1 draft (generated in this run", log)
        with self.assertRaises(ValueError):
            run_system2("A4 紙庫存", "offline_demo", replay={"raw": "{}", "kind": "invented"})

    def test_unreadable_draft_is_sent_back_not_executed(self):
        record = run_system2("比較 B001 和 B006 的 A4 紙庫存", "offline_demo",
                             replay={"raw": "not json at all", "label": "manual", "kind": "manual", "model": "hand-written draft"})
        first_plan, first_review = record["steps"][0], record["steps"][1]
        self.assertEqual(first_plan["status"], "format_error")
        self.assertEqual(first_review["verdict"], "revise")
        self.assertEqual([i["code"] for i in first_review["issues"]], ["MODEL_FORMAT"])
        # Nothing ran on the unreadable draft; the one revision produced the requirement that was executed.
        self.assertEqual(record["revisions"], 1)
        self.assertEqual(record["status"], "corrected")
        self.assertEqual(record["requirement_final"]["product_ids"], ["P001"])

    def test_mcp_connection_failure_is_reported_as_such(self):
        with patch("pipeline.MCPSession.__enter__", side_effect=MCPConnectionError("down")):
            record = run_system2("A4 紙庫存", "offline_demo")
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["error"]["code"], "connection_error")


class LivePipelineTests(TempLog):
    def run_live(self, fake, text, **kwargs):
        with patch("agents.call_model", fake):
            return run_system2(text, "live_llm", model="fake", api_key="k", **kwargs)

    def test_wrong_product_is_sent_back_and_corrected(self):
        fake = FakeModel([plan_json(branch_ids=["B001", "B006"], product_ids=["P012"]),
                          plan_json(branch_ids=["B001", "B006"], product_ids=["P001"])])
        record = self.run_live(fake, "比較 B001 和 B006 的 A4 紙庫存")
        self.assertEqual(record["status"], "corrected")
        self.assertEqual(record["revisions"], 1)
        self.assertEqual(record["requirement_initial"]["product_ids"], ["P012"])
        self.assertEqual(record["requirement_final"]["product_ids"], ["P001"])
        revision_payload = [p for role, p in fake.calls if role == "planner"][1]
        feedback = revision_payload["review_feedback"]
        self.assertEqual([(f["field"], f["expected"]) for f in feedback], [("product_ids", ["P001"])])
        self.assertEqual(revision_payload["previous_draft"]["requirement"]["product_ids"], ["P012"])
        self.assertEqual([s["stage"] for s in record["steps"]][:4], ["plan", "review", "review", "revise"])

    def test_reviewer_finding_on_an_unused_field_is_overruled(self):
        reviewer = json.dumps({"verdict": "revise", "issues": [{"field": "deadline_days", "problem": "No deadline was given",
                                                                "expected": None}]})
        fake = FakeModel([plan_json(branch_ids=["B001"], product_ids=["P001"])], [reviewer])
        record = self.run_live(fake, "B001 的 A4 紙庫存")
        self.assertEqual(record["status"], "passed")
        review = next(s for s in record["steps"] if s.get("agent") == "reviewer")
        self.assertEqual(len(review["overruled_issues"]), 1)
        self.assertEqual(review["active_issues"], [])

    def test_reviewer_finding_on_an_open_field_triggers_revision(self):
        reviewer = json.dumps({"verdict": "revise", "issues": [{"field": "action", "problem": "The user asked for low stock only",
                                                                "expected": "low_stock"}]})
        fake = FakeModel([plan_json(), plan_json(action="low_stock")], [reviewer])
        record = self.run_live(fake, "看一下哪裡需要注意")
        self.assertEqual(record["revisions"], 1)
        self.assertEqual(record["requirement_final"]["action"], "low_stock")

    def test_unparseable_output_twice_is_a_format_error(self):
        record = self.run_live(FakeModel(["Sure! Here is the plan.", "{not json"]), "A4 紙庫存")
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["error"]["code"], "model_format")
        self.assertIsNone(record["tool"])

    def test_api_error_is_recorded_without_running_tools(self):
        record = self.run_live(FakeModel([reply("", "api_error")]), "A4 紙庫存")
        self.assertEqual((record["status"], record["source"], record["error"]["code"]), ("error", "api_error", "api_error"))
        self.assertIsNone(record["tool_result"])

    def test_unknown_product_is_a_question_not_a_guess(self):
        fake = FakeModel([plan_json(product_ids=["P002"])])
        record = self.run_live(fake, "3D列印筆庫存")
        self.assertEqual(record["status"], "clarify")
        self.assertIn("UNKNOWN_PRODUCT", [i["code"] for i in record["clarification"]["issues"]])
        self.assertIsNone(record["tool"])


class BenchSystem2Tests(TempLog):
    def test_validator_feedback_leads_to_one_corrected_answer(self):
        catalog, request = case_inputs(CASES[0])
        right = offline_response(catalog, request)
        wrong = json.loads(right)
        wrong["total_cost"] = float(wrong.get("total_cost") or 0) + 999
        calls = []

        def fake(api_key, model, cat, req, instructions=None):
            calls.append(req)
            return reply(json.dumps(wrong) if len(calls) == 1 else right)

        with patch("service.call_model", fake):
            record = run_experiment_system2(catalog, request, "live_llm", "fake", "k", CASES[0]["id"])
        self.assertEqual(record["system2_status"], "corrected")
        self.assertEqual([a["role"] for a in record["attempts"]], ["planner", "validator", "planner"])
        self.assertNotEqual(record["attempts"][0]["audit"]["status"], "checks_passed")
        self.assertEqual(record["final_audit"]["status"], "checks_passed")
        self.assertIn("errors", calls[1]["review"])
        self.assertIn("Test bench", export_system2_markdown(list_runs()))

    def test_offline_mode_is_rejected(self):
        catalog, request = case_inputs(CASES[0])
        with self.assertRaises(ValueError):
            run_experiment_system2(catalog, request, "offline_demo")


if __name__ == "__main__":
    unittest.main()
