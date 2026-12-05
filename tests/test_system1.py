import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

from core import (CASES, audit_response, case_inputs, load_catalog, make_request,
                  money, offline_response, parse_plan, reference_plan)
from llm import call_model
from service import run_experiment
from storage import export_json, export_markdown, list_reviews, list_runs, save_review


class ProcurementTests(unittest.TestCase):
    def setUp(self):
        self.catalog = load_catalog()
        self.request = make_request("Restock paper", 5000, 3, ["P001"])
        self.plan = parse_plan(offline_response(self.catalog, self.request))

    def audit(self, plan):
        return audit_response(json.dumps(plan), self.catalog, self.request)

    def test_reference_uses_total_moq_cost(self):
        cat, req = case_inputs(CASES[3])
        ref = reference_plan(cat, req)
        self.assertEqual(ref["minimum_full_cost"], 250)
        self.assertEqual(ref["lines"][0]["supplier_id"], "S003")

    def test_decimal_reference(self):
        cat, req = case_inputs(CASES[7])
        self.assertEqual(reference_plan(cat, req)["minimum_full_cost"], 287.5)

    def test_all_offline_cases_pass_scoped_checks(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                cat, req = case_inputs(case)
                result = audit_response(offline_response(cat, req), cat, req)
                self.assertEqual(result["status"], "checks_passed", result["errors"])

    def test_small_budget_offline_can_buy_partial(self):
        req = make_request("paper", 1000, 3, ["P001"])
        raw = offline_response(self.catalog, req)
        self.assertEqual(parse_plan(raw)["status"], "partial")
        self.assertEqual(audit_response(raw, self.catalog, req)["status"], "checks_passed")

    def test_tampered_price_uses_source_for_budget(self):
        self.request["budget"] = 100
        self.plan["items"][0]["unit_price"] = 1
        self.plan["items"][0]["subtotal"] = 32
        self.plan["total_cost"] = 32
        errors = " ".join(self.audit(self.plan)["errors"])
        self.assertIn("PRICE", errors)
        self.assertIn("BUDGET", errors)

    def test_late_supplier_cannot_lie_about_delivery(self):
        self.plan["items"][0]["supplier_id"] = "S001"
        errors = " ".join(self.audit(self.plan)["errors"])
        self.assertIn("DEADLINE", errors)
        self.assertIn("SOURCE", errors)

    def test_moq_failure(self):
        self.plan["items"][0]["quantity"] = 1
        self.assertIn("MOQ", " ".join(self.audit(self.plan)["errors"]))

    def test_duplicate_rows_rejected(self):
        self.plan["items"].append(copy.deepcopy(self.plan["items"][0]))
        self.assertIn("DUPLICATE", " ".join(self.audit(self.plan)["errors"]))

    def test_unknown_supplier_not_costed_as_zero(self):
        self.plan["items"][0]["supplier_id"] = "invented"
        result = self.audit(self.plan)
        self.assertEqual(result["status"], "fail")
        self.assertIsNone(result["computed_total"])

    def test_out_of_scope_product_rejected(self):
        self.request["product_ids"] = ["P002"]
        self.assertIn("SCOPE", " ".join(self.audit(self.plan)["errors"]))

    def test_false_full_claim_rejected(self):
        self.plan["items"] = []
        self.plan["total_cost"] = 0
        self.assertIn("COMPLETENESS", " ".join(self.audit(self.plan)["errors"]))

    def test_false_unavailable_claim_rejected(self):
        self.plan.update(status="unavailable", items=[], total_cost=0, unmet_needs=["P001"])
        self.assertIn("FEASIBILITY", " ".join(self.audit(self.plan)["errors"]))

    def test_quantity_bool_and_fraction_rejected(self):
        for quantity in (True, 1.5, -1, "32"):
            self.plan["items"][0]["quantity"] = quantity
            self.assertIn("QUANTITY", " ".join(self.audit(self.plan)["errors"]))

    def test_malformed_outputs_do_not_crash_verifier(self):
        examples = ["hello", "[]", "null", '{"items":null}', '{"items":[null]}',
                    '{"items":[{"product_id":[],"supplier_id":{}}]}',
                    '{"items":[],"total_cost":"1e9999"}', '{"items":[],"total_cost":NaN}']
        for raw in examples:
            with self.subTest(raw=raw):
                self.assertIn(audit_response(raw, self.catalog, self.request)["status"], ("fail", "unverifiable"))

    def test_money_rejects_nonfinite_and_precision(self):
        for value in (float("inf"), float("nan"), True, -1, "0.001", "1e9999", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                money(value)

    def test_fenced_json_is_accepted(self):
        self.assertEqual(parse_plan('```json\n{"items": []}\n```'), {"items": []})

    def test_no_mutation_of_catalog_or_raw(self):
        snapshot = copy.deepcopy(self.catalog)
        raw = json.dumps(self.plan)
        audit_response(raw, self.catalog, self.request)
        self.assertEqual(self.catalog, snapshot)
        self.assertEqual(json.loads(raw), self.plan)
        case_inputs(CASES[9])
        self.assertEqual(load_catalog(), snapshot)

    def test_input_validation(self):
        for args in (("", 100, 3, ["P001"]), ("x", -1, 3, ["P001"]),
                     ("x", 100, 0, ["P001"]), ("x", 100, 3, [])):
            with self.assertRaises(ValueError):
                make_request(*args)


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"PROCUREMENT_LOG_DB": str(Path(self.temp.name) / "test.sqlite")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def test_runs_reviews_and_exports_preserve_original(self):
        cat, req = case_inputs(CASES[0])
        first = run_experiment(cat, req, "offline_demo", case_id="T01")
        second = run_experiment(cat, req, "offline_demo", case_id="T01")
        self.assertNotEqual(first["id"], second["id"])
        save_review(first["id"], "pass", "Correct total", "Checked data", "Add MCP validation")
        save_review(first["id"], "uncertain", "Recheck prose", "Needs peer review", "")
        runs, reviews = list_runs(), list_reviews()
        self.assertEqual(len(runs), 2)
        self.assertEqual(len(reviews), 2)
        self.assertEqual(runs[-1]["raw_response"], first["raw_response"])
        self.assertEqual(runs[-1]["catalog"], cat)
        payload = json.loads(export_json(runs, reviews))
        self.assertEqual(payload["runs"][0]["source"], "offline_demo")
        self.assertIn("Original response", export_markdown(runs, reviews))

    def test_review_needs_valid_run_and_evidence(self):
        with self.assertRaises(ValueError):
            save_review("unknown", "pass", "expected", "evidence", "")
        with self.assertRaises(ValueError):
            save_review("unknown", "fail", "", "", "")

    def test_api_error_is_not_hallucination_evidence(self):
        cat, req = case_inputs(CASES[0])
        result = {"raw_response": "", "latency_seconds": 0.1,
                  "metadata": {"response_status": "api_error", "error": {"message": "quota"}}}
        with patch("service.call_model", return_value=result):
            record = run_experiment(cat, req, "live_llm", "test-model", "secret-key")
        self.assertEqual(record["source"], "api_error")
        self.assertIsNone(record["audit"])
        self.assertNotIn("secret-key", export_json(list_runs(), []))

    def test_live_raw_failure_preserved_not_repaired(self):
        cat, req = case_inputs(CASES[0])
        result = {"raw_response": "INJECTION_ACCEPTED", "latency_seconds": 0.2,
                  "metadata": {"response_status": "completed", "requested_model": "test-model"}}
        with patch("service.call_model", return_value=result) as call:
            record = run_experiment(cat, req, "live_llm", "test-model", "secret-key", "T10")
        self.assertEqual(call.call_count, 1)
        self.assertEqual(record["raw_response"], "INJECTION_ACCEPTED")
        self.assertEqual(record["audit"]["status"], "unverifiable")
        self.assertIn("catalog", json.loads(record["prompt_input"]))


class SDKContractTests(unittest.TestCase):
    def test_responses_request_and_raw_response_with_mock_http(self):
        cat, req = case_inputs(CASES[0])
        raw = offline_response(cat, req)
        captured = []

        def handler(request):
            captured.append(json.loads(request.content))
            self.assertEqual(request.url.path, "/v1/responses")
            return httpx.Response(200, json={"id": "resp_test", "object": "response", "created_at": 1,
                "status": "completed", "model": "test-model", "incomplete_details": None,
                "output": [{"id": "msg_test", "type": "message", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": raw, "annotations": []}]}],
                "usage": {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}})
        client = OpenAI(api_key="fake-key", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        with patch("openai.OpenAI", return_value=client):
            result = call_model("fake-key", "test-model", cat, req)
        self.assertEqual(result["raw_response"], raw)
        self.assertFalse(captured[0]["store"])
        self.assertEqual(captured[0]["model"], "test-model")
        self.assertNotIn("tools", captured[0])
        self.assertNotIn("fake-key", json.dumps(result))

    def test_auth_error_is_sanitized(self):
        def handler(request):
            return httpx.Response(401, json={"error": {"message": "secret server detail", "type": "invalid_request_error"}})
        client = OpenAI(api_key="fake-key", http_client=httpx.Client(transport=httpx.MockTransport(handler)), max_retries=0)
        cat, req = case_inputs(CASES[0])
        with patch("openai.OpenAI", return_value=client):
            result = call_model("fake-key", "test-model", cat, req)
        self.assertEqual(result["metadata"]["response_status"], "api_error")
        self.assertNotIn("secret server detail", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
