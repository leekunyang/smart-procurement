import copy
import json
import os
import tempfile
import unittest
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from mcp import Client
from mcp_server import mcp
from chain import load_chain, inventory, summary, plan_restock
from chain_assistant import run_chain_chat, offline_route


class ChainTests(unittest.TestCase):
    def test_ten_distinct_complete_branches(self):
        data = load_chain()
        self.assertEqual(len(data['branches']), 10)
        self.assertEqual(len({b['id'] for b in data['branches']}), 10)
        self.assertEqual(len(data['inventory']), 120)
        self.assertEqual(len({(r['branch_id'], r['product_id']) for r in data['inventory']}), 120)
        self.assertTrue(all(s['sku_count'] == 12 for s in summary(data=data)['branches']))
        self.assertEqual(len(inventory(['B001'], ['P001'])['rows']), 1)
        self.assertNotEqual(inventory(['B001'], ['P001'])['rows'][0]['stock'],
                            inventory(['B002'], ['P001'])['rows'][0]['stock'])

    def test_conservation_shared_budget_and_source_snapshot_unchanged(self):
        data = load_chain()
        before = copy.deepcopy(data)
        plan = plan_restock(budget=5000, deadline_days=3, data=data)
        self.assertEqual(before, data)
        balances = {(r['branch_id'], r['product_id']): r['stock'] for r in data['inventory']}
        outbound = defaultdict(int)
        for t in plan['transfers']:
            self.assertGreater(t['quantity'], 0)
            self.assertNotEqual(t['from_branch'], t['to_branch'])
            self.assertLessEqual(t['lead_days'], 3)
            balances[(t['from_branch'], t['product_id'])] -= t['quantity']
            balances[(t['to_branch'], t['product_id'])] += t['quantity']
            outbound[(t['from_branch'], t['product_id'])] += t['quantity']
        cost = Decimal(0)
        for p in plan['purchases']:
            self.assertGreaterEqual(p['quantity'], p['moq'])
            q = next(q for q in data['quotes'] if q['product_id'] == p['product_id'] and q['supplier_id'] == p['supplier_id'])
            self.assertEqual(p['unit_price'], q['unit_price'])
            self.assertLessEqual(p['lead_days'], 3)
            self.assertEqual(Decimal(str(p['subtotal'])), Decimal(str(q['unit_price'])) * p['quantity'])
            cost += Decimal(str(p['subtotal']))
            balances[(p['branch_id'], p['product_id'])] += p['quantity']
        self.assertEqual(cost, Decimal(str(plan['purchase_total'])))
        self.assertLessEqual(cost, 5000)
        self.assertEqual(Decimal(str(plan['remaining_budget'])) + cost, 5000)
        for r in data['inventory']:
            key = r['branch_id'], r['product_id']
            self.assertLessEqual(outbound[key], max(0, r['stock'] - r['target_stock']))
            self.assertGreaterEqual(balances[key], 0)
        for b in plan['balances']:
            self.assertEqual(b['stock_after'], balances[(b['branch_id'], b['product_id'])])
        self.assertEqual(sum(balances.values()), sum(r['stock'] for r in data['inventory']) + sum(p['quantity'] for p in plan['purchases']))

    def test_zero_budget_one_day_and_unquoted_product(self):
        plan = plan_restock(budget=0, deadline_days=1)
        self.assertEqual(plan['purchases'], [])
        regions = {b['id']: b['region'] for b in load_chain()['branches']}
        self.assertTrue(all(regions[t['from_branch']] == regions[t['to_branch']] for t in plan['transfers']))
        missing = plan_restock(['B002'], ['P011'], allow_transfers=False, fill_target=True)
        self.assertEqual(missing['purchases'], [])
        self.assertEqual(missing['status'], 'unavailable')
        self.assertTrue(missing['unmet_needs'])

    def test_invalid_inputs_and_no_need(self):
        for kwargs in ({'branch_ids': ['B999']}, {'product_ids': ['P999']}, {'branch_ids': []},
                       {'budget': -1}, {'budget': 'NaN'}, {'budget': '1.001'}, {'deadline_days': 1.5}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan_restock(**kwargs)
        data = load_chain()
        for r in data['inventory']:
            r['stock'] = r['target_stock']
        plan = plan_restock(data=data)
        self.assertEqual(plan['status'], 'full')
        self.assertEqual(plan['purchase_total'], 0)
        self.assertEqual(plan['transfers'], [])

    def test_offline_route_chinese_conditions(self):
        route = offline_route('預算五千元、三天內，幫 B001 補滿 A4 紙', load_chain())
        self.assertEqual(route.action, 'restock')
        self.assertEqual(route.branch_ids, ['B001'])
        self.assertEqual(route.budget, 5000)
        self.assertEqual(route.deadline_days, 3)
        self.assertTrue(route.fill_target)
        with self.assertRaises(ValueError):
            offline_route('幫 B001 補滿 A4，1.5天到貨', load_chain())

    def test_model_cannot_invent_ids_or_write_tools(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'PROCUREMENT_LOG_DB': str(Path(tmp)/'runs.sqlite')}):
            for raw in ('{"action":"restock","branch_ids":["B999"]}', '{"action":"delete_inventory"}',
                        '{"action":"restock","budget":-1}'):
                mock_result = {'raw_response': raw, 'metadata': {'response_status': 'completed'}, 'latency_seconds': 0}
                with patch('chain_assistant.call_model', return_value=mock_result), patch('chain_assistant.call_tool', return_value=(load_chain(), {'tool':'get_chain_catalog'})) as tool:
                    record = run_chain_chat('test', 'live_llm', 'model', 'token')
                self.assertEqual(tool.call_count, 1)
                self.assertIsNone(record['tool_result'])
                self.assertEqual(record['routing_error'], 'invalid_route')

    def test_json_with_prose_and_explicit_scope_protection(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'PROCUREMENT_LOG_DB': str(Path(tmp)/'runs.sqlite')}):
            for branch_ids, expected_calls in [(['B001'], 2), (None, 1)]:
                raw = '```json\n' + json.dumps({'action':'restock', 'branch_ids':branch_ids, 'budget':5000}) + '\n```\nNote: simulated.'
                model_result = {'raw_response':raw, 'metadata':{'response_status':'completed'}}
                responses = [(load_chain(), {'tool':'get_chain_catalog'}),
                             (plan_restock(['B001'], budget=5000), {'tool':'plan_chain_restock'})]
                with patch('chain_assistant.call_model', return_value=model_result), patch('chain_assistant.call_tool', side_effect=responses) as tool:
                    record = run_chain_chat('幫 B001 補貨', 'live_llm', 'model', 'token')
                self.assertEqual(tool.call_count, expected_calls)
                if expected_calls == 2:
                    self.assertEqual(record['resolved_arguments']['branch_ids'], ['B001'])
                    self.assertEqual(record['raw_response'], raw)
                else:
                    self.assertEqual(record['routing_error'], 'invalid_route')


class ChainMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_enforce_scope_and_validate_ids(self):
        async with Client(mcp) as client:
            result = await client.call_tool('get_branch_inventory', {'branch_ids':['B003'], 'product_ids':['P001']})
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured_content['rows'][0]['branch_id'], 'B003')
            invalid = await client.call_tool('plan_chain_restock', {'branch_ids':['B999']})
            self.assertTrue(invalid.is_error)
            plan = await client.call_tool('plan_chain_restock', {'branch_ids':['B001','B002'], 'budget':1000})
            self.assertFalse(plan.is_error)
            self.assertLessEqual(plan.structured_content['purchase_total'], 1000)
            self.assertFalse(plan.structured_content['executed'])


if __name__ == '__main__':
    unittest.main()
