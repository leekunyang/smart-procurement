import json
import os
import unittest
from unittest.mock import patch
import httpx
from openai import OpenAI
from llm import call_model


class CloudflareTests(unittest.TestCase):
    def test_chat_endpoint_and_result(self):
        account = "a" * 32
        captured = []
        def handler(request):
            captured.append(request)
            return httpx.Response(200, json={
                "id": "cf-test", "object": "chat.completion", "created": 1,
                "model": "@cf/meta/llama-3.1-8b-instruct",
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": '{"answer":"庫存8包"}'}}]})
        def factory(**kwargs):
            self.assertEqual(kwargs["base_url"], f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1")
            return OpenAI(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        with patch.dict(os.environ, {"AI_PROVIDER": "cloudflare", "CLOUDFLARE_ACCOUNT_ID": account}), patch("openai.OpenAI", side_effect=factory):
            result = call_model("secret-token", "@cf/meta/llama-3.1-8b-instruct", {}, {"text": "庫存"}, "Return JSON")
        self.assertTrue(str(captured[0].url).endswith("/ai/v1/chat/completions"))
        payload = json.loads(captured[0].content)
        self.assertEqual(payload["messages"][0]["content"], "Return JSON")
        self.assertNotIn("store", payload)
        self.assertEqual(result["metadata"]["response_status"], "completed")
        self.assertIn("庫存8包", result["raw_response"])
        self.assertNotIn("secret-token", json.dumps(result))

    def test_missing_account_never_sends_request(self):
        with patch.dict(os.environ, {"AI_PROVIDER": "cloudflare", "CLOUDFLARE_ACCOUNT_ID": ""}), patch("openai.OpenAI") as client:
            with self.assertRaises(ValueError):
                call_model("token", "model", {}, {})
            client.assert_not_called()

    def test_api_failure_is_safe(self):
        def handler(request):
            return httpx.Response(403, json={"error": {"message": "secret-token", "type": "permission_error"}})
        client = OpenAI(api_key="secret-token", max_retries=0, http_client=httpx.Client(transport=httpx.MockTransport(handler)))
        with patch.dict(os.environ, {"AI_PROVIDER": "cloudflare", "CLOUDFLARE_ACCOUNT_ID": "a"*32}), patch("openai.OpenAI", return_value=client):
            result = call_model("secret-token", "model", {}, {})
        self.assertEqual(result["metadata"]["response_status"], "api_error")
        self.assertEqual(result["metadata"]["error"]["http_status"], 403)
        self.assertNotIn("secret-token", json.dumps(result))
