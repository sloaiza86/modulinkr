"""Comprueba errores de cuota, transporte de eventos y disponibilidad del proveedor."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from modbus_ai_provider import ProviderCallError, ProviderQuotaError, _response_from_sse_lines, post_native_response, post_responses, test_provider_connection as check_provider_connection


class ProviderAdapterTests(unittest.TestCase):
    @staticmethod
    def native_payload(part, *, search=False):
        return {"instructions": "Extract the catalog", "input": [{"role": "user", "content": [part]}],
                "text": {"format": {"schema": {"type": "object", "properties": {"ok": {"const": True}},
                                              "required": ["ok"], "additionalProperties": False}}},
                "tools": [{"type": "web_search"}] if search else []}

    @patch("modbus_ai_provider._post_provider_json")
    def test_claude_uses_inline_pdf_and_native_structured_output(self, call):
        call.return_value = {"stop_reason": "end_turn", "content": [{"type": "text", "text": '{"ok":true}'}]}
        config = dict(provider="anthropic", model="claude-example", base_url="https://api.anthropic.com/v1")
        payload = self.native_payload({"type": "input_file", "file_data": "data:application/pdf;base64,ZmFrZQ=="})
        self.assertEqual(post_native_response(config, "example-key", payload)["status"], "completed")
        _, _, body, resource = call.call_args.args
        self.assertEqual(resource, "messages")
        self.assertEqual(body["messages"][0]["content"][0]["source"]["data"], "ZmFrZQ==")
        self.assertEqual(body["output_config"]["format"]["schema"]["properties"]["ok"], {"enum": [True]})
        self.assertEqual(call.call_args.kwargs["authentication"]["x-api-key"], "example-key")

    @patch("modbus_ai_provider._post_provider_json")
    def test_gemini_requires_grounded_search_before_structured_generation(self, call):
        config = dict(provider="gemini", model="models/gemini-example", base_url="https://generativelanguage.googleapis.com/v1beta")
        payload = self.native_payload({"type": "input_text", "text": "Fixture device"}, search=True)
        candidate = {"finishReason": "STOP", "content": {"parts": [{"text": "Source notes"}]}}
        call.return_value = {"candidates": [candidate]}
        with self.assertRaises(ProviderCallError):
            post_native_response(config, "example-key", payload)
        call.assert_called_once()
        call.reset_mock()
        grounded = {**candidate, "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://example.org/manual"}}]}}
        final = {**candidate, "content": {"parts": [{"text": '{"ok":true}'}]}}
        call.side_effect = [{"candidates": [grounded]}, {"candidates": [final]}]
        events = []
        self.assertEqual(post_native_response(config, "example-key", payload, on_event=events.append)["output_text"], '{"ok":true}')
        search, extraction = call.call_args_list
        self.assertEqual(search.args[2]["tools"], [{"googleSearch": {}}])
        self.assertEqual(extraction.args[3], "models/gemini-example:generateContent")
        self.assertIn("https://example.org/manual", extraction.args[2]["contents"][0]["parts"][1]["text"])
        self.assertEqual(extraction.args[2]["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(extraction.kwargs["authentication"], {"x-goog-api-key": "example-key"})
        self.assertEqual(events[0]["type"], "response.web_search_call.searching")

    def test_only_confirmed_billing_errors_report_exhausted_credit(self):
        with patch("modbus_ai_provider._addresses",return_value=["192.0.2.2"]), \
                patch("modbus_ai_provider._PinnedHttpsConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 429
            for code, expected in (("insufficient_quota",ProviderQuotaError),("rate_limit_exceeded",ProviderCallError)):
                with self.subTest(code=code):
                    response.read.return_value = json.dumps({"error":{"code":code}}).encode()
                    with self.assertRaises(ProviderCallError) as caught:
                        post_responses("https://example.org/v1","",{})
                    self.assertIs(type(caught.exception),expected)

    def test_stream_forwards_activity_and_returns_final_response(self):
        result = {"status": "completed", "output_text": "{}"}
        events = [{"type": "response.created"}, {"type": "response.completed", "response": result}]
        lines = [line for item in events for line in (b"data: " + json.dumps(item).encode() + b"\n", b"\n")]
        received = []
        self.assertEqual(_response_from_sse_lines(lines, received.append), result)
        self.assertEqual(received, events)

    def test_connection_requires_positive_structured_response(self):
        with patch("modbus_ai_provider.post_responses") as call:
            config = {"model": "example", "base_url": "https://example.org/v1"}
            call.return_value = {"output_text": '{"ok":false}'}
            with self.assertRaises(ProviderCallError):
                check_provider_connection(config, "example-key", security_mode="production")
            call.return_value = {"output_text": '{"ok":true}'}
            check_provider_connection(config, "example-key", security_mode="production")
            self.assertFalse(call.call_args.kwargs["allow_loopback"])
