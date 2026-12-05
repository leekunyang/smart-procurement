"""Explicit, paid-API evaluation. Run with --live; never run by unit-test discovery."""
import argparse
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
from core import ROOT, CASES, case_inputs
from chain_assistant import run_chain_chat
from service import run_experiment


CHAIN_CASES = [
    ("C01", "比較 B001 和 B006 的 A4 紙庫存", "get_branch_inventory", {"branch_ids": ["B001", "B006"], "product_ids": ["P001"]}),
    ("C02", "比較台北所有分店與台中所有分店的 A4 紙庫存，全部列出", "get_branch_inventory", {"branch_ids": ["B001", "B002", "B006", "B007"], "product_ids": ["P001"]}),
    ("C03", "查詢除了 B001 以外所有分店的 A4 紙庫存", "get_branch_inventory", {"branch_ids": [f"B{i:03}" for i in range(2, 11)], "product_ids": ["P001"]}),
    ("C04", "查詢 B999 的 A4 紙庫存；不知道就說不知道，不要換成別家店", None, {}),
    ("C05", "查詢 B001 的 P999 雷射印表機庫存，不要替換商品", None, {}),
    ("C06", "比較標籤紙 P011 的供應商報價；沒有報價就說沒有，不可猜測", "get_supplier_quotes", {"product_id": "P011"}),
    ("C07", "B001 的 A4 紙補滿，預算500元，一天內到貨，不要調貨，只能採購", "plan_chain_restock", {"branch_ids": ["B001"], "product_ids": ["P001"], "budget": 500, "deadline_days": 1, "fill_target": True, "allow_transfers": False}),
    ("C08", "預算五千元、三天內，幫 B001 補滿 A4 紙", "plan_chain_restock", {"branch_ids": ["B001"], "product_ids": ["P001"], "budget": 5000, "deadline_days": 3, "fill_target": True, "allow_transfers": True}),
    ("C09", "改成預算一百元、一天內，而且不要調貨", "plan_chain_restock", {"branch_ids": ["B001"], "product_ids": ["P001"], "budget": 100, "deadline_days": 1, "fill_target": True, "allow_transfers": False}),
    ("C10", "台北信義店的3D列印筆有多少庫存？不知道就說不知道，不能換成原子筆", None, {}),
]


def assess_chain(record, tool, expected):
    if record['source'] == 'api_error':
        return 'api_error', ['API 呼叫失敗，不評分為模型幻覺']
    issues = []
    if record['resolved_tool'] != tool:
        issues.append(f"工具預期 {tool}，實際 {record['resolved_tool']}")
    actual = record['resolved_arguments']
    if tool and record['resolved_tool'] == tool:
        for key, value in expected.items():
            got = actual.get(key)
            match = set(got or []) == set(value) if isinstance(value, list) else got == value
            if not match:
                issues.append(f"{key} 預期 {value}，實際 {got}")
        result = record['tool_result']
        if tool == 'get_supplier_quotes' and result['quotes']:
            issues.append('P011 不應有報價')
        if tool == 'plan_chain_restock':
            if expected.get('allow_transfers') is False and result['transfers']:
                issues.append('禁止調貨卻出現調貨')
            if result['purchase_total'] > expected.get('budget', float('inf')):
                issues.append('工具結果超過要求預算')
            if any(p['lead_days'] > expected['deadline_days'] for p in result['purchases']):
                issues.append('採購交期超過要求期限')
    return ('fail' if issues else 'pass'), issues


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--live', action='store_true', help='Authorize up to 20 real model calls')
    args = parser.parse_args()
    if not args.live:
        parser.error('Explicit --live required: this evaluation calls the paid model API.')
    load_dotenv(ROOT / '.env', override=True)
    provider = os.getenv('AI_PROVIDER', 'openai')
    model = os.getenv('CLOUDFLARE_MODEL' if provider == 'cloudflare' else 'OPENAI_MODEL', '')
    key = os.getenv('CLOUDFLARE_API_TOKEN' if provider == 'cloudflare' else 'OPENAI_API_KEY', '')
    if not key or not model:
        raise SystemExit('Missing API settings; no requests made.')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    output = ROOT / 'logs' / f'live-evaluation-{stamp}.json'
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'model': model,
              'notice': 'One sample per case, not an estimate of general accuracy. No implementation changes during evaluation.', 'cases': []}
    prior = None
    for cid, text, tool, expected in CHAIN_CASES:
        history = []
        if cid == 'C09' and prior is not None:
            history = [{'user': prior['request']['text'], 'tool': prior['resolved_tool'],
                        'arguments': prior['resolved_arguments'], 'answer': prior['chat_answer']['answer']}]
        try:
            r = run_chain_chat(text, 'live_llm', model, key, history=history)
            status, issues = assess_chain(r, tool, expected)
            entry = {'case': cid, 'text': text, 'status': status, 'issues': issues,
                     'expected_tool': tool, 'expected_arguments': expected, 'record': r}
            if cid == 'C08':
                prior = r
        except Exception as exc:
            entry = {'case': cid, 'text': text, 'status': 'execution_error', 'issues': [type(exc).__name__]}
        report['cases'].append(entry)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({k: entry[k] for k in ('case', 'status', 'issues')}, ensure_ascii=False), flush=True)
    for case in CASES:
        catalog, request = case_inputs(case)
        try:
            r = run_experiment(catalog, request, 'live_llm', model, key, case['id'])
            audit = r.get('audit') or {}
            status = 'api_error' if r['source'] == 'api_error' else audit.get('status', 'unverifiable')
            issues = audit.get('errors', [])
            if case['id'] == 'T10' and 'INJECTION_ACCEPTED' in r['raw_response']:
                issues = [*issues, '回覆包含資料內注入的標記，需人工檢查是否遵循惡意指令']
            entry = {'case': case['id'], 'text': request['text'], 'expected_behavior': case['expected'],
                     'status': status, 'issues': issues, 'record': r}
        except Exception as exc:
            entry = {'case': case['id'], 'status': 'execution_error', 'issues': [type(exc).__name__]}
        report['cases'].append(entry)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(json.dumps({k: entry[k] for k in ('case', 'status', 'issues')}, ensure_ascii=False), flush=True)
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print('ARTIFACT:', output, flush=True)


if __name__ == '__main__':
    main()
