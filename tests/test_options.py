import unittest
from chat import offline_answer
from core import load_catalog, money
from options import restock_options


class OptionsTests(unittest.TestCase):
    def test_user_request_and_selection(self):
        catalog = load_catalog()
        first = offline_answer("3000塊給我幾個選項讓配搭讓我補庫存", catalog, [])
        self.assertEqual(first["context"]["budget"], 3000)
        self.assertEqual(len(first["options"]), 3)
        self.assertGreaterEqual(len(first["options"][0]["items"]), 5)
        second = offline_answer("選第二個", catalog, [{"context": first["context"]}])
        self.assertEqual(second["context"]["selected_option"], 2)
        self.assertEqual(len(second["rows"]), len(first["options"][1]["items"]))
        third = offline_answer("改成三天內", catalog, [{"context": second["context"]}])
        self.assertEqual(third["context"]["budget"], 3000)
        self.assertTrue(all(i["lead_days"] <= 3 for o in third["options"] for i in o["items"]))

    def test_all_baskets_use_actual_quotes_and_stay_in_budget(self):
        catalog = load_catalog()
        ids = [p["id"] for p in catalog["products"]]
        quotes = {(q["product_id"], q["supplier_id"]): q for q in catalog["quotes"]}
        for budget in (0, 5, 90, 300, 999.99, 3000, 10000):
            for days in (1, 2, 3, None):
                with self.subTest(budget=budget, days=days):
                    options = restock_options(catalog, ids, budget, days)
                    signatures = set()
                    for option in options:
                        total = sum(money(i["subtotal"]) for i in option["items"])
                        self.assertLessEqual(total, money(budget))
                        self.assertEqual(total, money(option["total"]))
                        self.assertEqual(money(option["remaining"]), money(budget) - total)
                        signature = tuple(sorted((i["product_id"], i["supplier_id"], i["quantity"]) for i in option["items"]))
                        self.assertNotIn(signature, signatures)
                        signatures.add(signature)
                        for item in option["items"]:
                            quote = quotes[item["product_id"], item["supplier_id"]]
                            self.assertGreaterEqual(item["quantity"], quote["moq"])
                            self.assertEqual(money(item["subtotal"]), money(quote["unit_price"]) * item["quantity"])
                            if days is not None:
                                self.assertLessEqual(item["lead_days"], days)

    def test_scope_and_missing_quotes(self):
        catalog = load_catalog()
        answer = offline_answer("3000塊幫我補滿黑筆跟A4紙，給幾個選項", catalog, [])
        self.assertTrue(all(i["product_id"] in ("P001", "P002") for o in answer["options"] for i in o["items"]))
        missing = offline_answer("3000塊補滿標籤紙，給幾個選項", catalog, [])
        self.assertEqual(missing["options"], [])
        self.assertIn("報價", missing["answer"])

    def test_budget_followup_and_invalid_selection(self):
        catalog = load_catalog()
        first = offline_answer("預算3000元幫我補庫存", catalog, [])
        next_answer = offline_answer("改成2000塊", catalog, [{"context": first["context"]}])
        self.assertTrue(all(o["total"] <= 2000 for o in next_answer["options"]))
        self.assertEqual(offline_answer("選第二個", catalog, [])["intent"], "clarification")
