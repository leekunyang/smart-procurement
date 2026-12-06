import unittest

from mcp import Client
from mcp_server import mcp
from mcp_client import call_tool_async


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_and_sdk_version(self):
        async with Client(mcp) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            self.assertEqual(len(names), 14)
            for name in ("check_request_scope", "verify_chain_result", "compare_supplier_quotes"):
                self.assertIn(name, names)
            self.assertIn("plan_chain_restock", names)
            self.assertIn("validate_purchase_plan", names)
            status = await client.call_tool("get_server_status", {})
            self.assertFalse(status.is_error)
            self.assertTrue(status.structured_content["sdk_version"].startswith("2."))

    async def test_inventory_missing_quotes_and_invalid_id(self):
        async with Client(mcp) as client:
            stock = await client.call_tool("get_inventory", {"product_ids": ["P001"]})
            self.assertEqual(stock.structured_content["products"][0]["stock"], 8)
            quote = await client.call_tool("get_supplier_quotes", {"product_id": "P011"})
            self.assertEqual(quote.structured_content["quotes"], [])
            unknown = await client.call_tool("get_inventory", {"product_ids": ["P999"]})
            self.assertTrue(unknown.is_error)

    async def test_moq_budget_and_input_validation(self):
        async with Client(mcp) as client:
            args = {"product_ids": ["P004"], "budget": 400, "deadline_days": 3}
            result = await client.call_tool("calculate_restock_plan", args)
            self.assertEqual(result.structured_content["minimum_full_cost"], 250)
            result = await client.call_tool("calculate_restock_plan", {**args, "budget": 100})
            self.assertFalse(result.structured_content["full_feasible"])
            result = await client.call_tool("calculate_restock_plan", {**args, "budget": -1})
            self.assertTrue(result.is_error)
            result = await client.call_tool("validate_purchase_plan", {**args, "raw_response": "not json"})
            self.assertEqual(result.structured_content["status"], "unverifiable")

    async def test_real_stdio_subprocess(self):
        data, trace = await call_tool_async("get_catalog")
        self.assertEqual(len(data["products"]), 12)
        self.assertEqual(trace["transport"], "stdio")
        self.assertTrue(trace["protocol_version"])


if __name__ == "__main__":
    unittest.main()
