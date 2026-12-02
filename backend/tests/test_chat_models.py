"""独立运行：python -m unittest discover -s tests -p test_chat_models.py。"""

import gzip
import importlib
import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from langchain_core.messages import HumanMessage

from app.utils.chat_models import build_chat_model, normalize_model_config


class ChatModelTests(unittest.IsolatedAsyncioTestCase):
    def test_deepseek_failover_disables_thinking(self):
        for url, model, expected in (
            ("https://api.deepseek.com", "deepseek-flash", {"thinking": {"type": "disabled"}}),
            ("https://api.deepseek.com/v1", "deepseek-v4-pro", {"thinking": {"type": "disabled"}}),
            ("https://other.example/v1", "deepseek-flash", None),
            ("https://api.deepseek.com", "deepseek-reasoner", None),
        ):
            with self.subTest(url=url, model=model):
                llm = build_chat_model({"base_url": url, "model": model, "api_key": "test-secret"}, timeout=12)
                self.assertEqual(llm.extra_body, expected)

    async def test_proxy_mislabeled_gzip_and_normal_gzip(self):
        from app.utils.gemini_proxy_transport import GeminiProxyTransport

        transport = GeminiProxyTransport()
        request = httpx.Request("POST", "https://proxy.example/v1beta/models/test:generateContent")
        body = b'{"candidates": []}'
        try:
            for raw in (body, gzip.compress(body)):
                with self.subTest(compressed=raw != body):
                    response = httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(raw), request=request)
                    with patch.object(transport._async, "send", return_value=response):
                        repaired = await transport.handle_async_request(request)
                    self.assertEqual(repaired.json(), {"candidates": []})
                    response = httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=httpx.ByteStream(raw), request=request)
                    with patch.object(transport._sync, "send", return_value=response):
                        repaired = transport.handle_request(request)
                    self.assertEqual(repaired.json(), {"candidates": []})
        finally:
            transport.close()
            await transport.aclose()

    def test_migration_preserves_existing_config(self):
        from importlib.util import module_from_spec, spec_from_file_location
        from pathlib import Path

        import sqlalchemy as sa
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        path = Path(__file__).parents[1] / "app/alembic/versions/2026_10_20_1200_a418b9f76c21.py"
        spec = spec_from_file_location("model_protocol_migration", path)
        migration = module_from_spec(spec)
        spec.loader.exec_module(migration)
        with sa.create_engine("sqlite://").begin() as connection:
            connection.execute(sa.text("CREATE TABLE qqbot_ai_config (id INTEGER PRIMARY KEY, model VARCHAR(128))"))
            connection.execute(sa.text("INSERT INTO qqbot_ai_config VALUES (1, 'old-model')"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                row = connection.execute(sa.text("SELECT model, provider, tools_enabled, use_temperature FROM qqbot_ai_config")).one()
                self.assertEqual(tuple(row), ("old-model", "openai", 1, 1))
                migration.downgrade()
            self.assertEqual(connection.execute(sa.text("SELECT model FROM qqbot_ai_config")).scalar(), "old-model")

    def test_web_config_validation(self):
        from pydantic import ValidationError

        from app.modules.qqbot.bot.schema import QqBotAiConfigUpdateSchema

        config = QqBotAiConfigUpdateSchema(base_url="https://proxy.example/v1beta/models/gemini-test:generateContent?key=secret")
        self.assertEqual(config.provider, "google_genai")
        self.assertEqual(config.model, "gemini-test")
        self.assertEqual(config.api_key, "secret")
        self.assertNotIn("key=", config.base_url)
        with self.assertRaises(ValidationError):
            QqBotAiConfigUpdateSchema(provider="unknown")

    def test_full_url_and_secret(self):
        values = normalize_model_config({
            "base_url": " https://proxy.example/prefix/v1beta/models/gemini-3.5-flash-lite:generateContent?key=test-secret\u00a0",
        })
        self.assertEqual(values, {
            "base_url": "https://proxy.example/prefix/v1beta",
            "provider": "google_genai", "model": "gemini-3.5-flash-lite", "api_key": "test-secret",
        })
        self.assertEqual(normalize_model_config(values), values)
        for url in ("file:///tmp/model", "https://user:secret@example.com/v1", "invalid"):
            with self.assertRaises(ValueError):
                normalize_model_config({"base_url": url})

    async def test_protocol_requests_and_tool_responses(self):
        cases = [
            ("openai", "https://proxy.example/v1/chat/completions", "/v1/chat/completions", {
                "id": "chat-1", "object": "chat.completion", "created": 1, "model": "test-model",
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}],
            }),
            ("google_genai", "https://proxy.example/prefix/v1beta", "/prefix/v1beta/models/test-model:generateContent", {
                "candidates": [{"content": {"role": "model", "parts": [{"text": "OK"}]}, "finishReason": "STOP"}],
            }),
            ("anthropic", "https://proxy.example/v1/messages", "/v1/messages", {
                "id": "msg-1", "type": "message", "role": "assistant", "model": "test-model",
                "content": [{"type": "text", "text": "OK"}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }),
        ]
        for provider, url, expected_path, response in cases:
            with self.subTest(provider=provider):
                requests = []

                transport = httpx

                llm = build_chat_model({
                    "provider": provider, "model": "test-model", "api_key": "test-secret",
                    "base_url": url, "temperature": 0,
                }, timeout=12, max_retries=0)

                def weather(city: str) -> str:
                    """Get weather for a city."""
                    return city

                if provider in {"openai", "anthropic"}:
                    client = llm.root_async_client._client if provider == "openai" else llm._async_client._client
                    transport = importlib.import_module(next(
                        base.__module__.split(".")[0] for base in type(client).__mro__
                        if base.__module__.startswith("httpx")
                    ))
                async def send(request, *, recorded=requests, module=transport, payload=response, **kwargs):
                    recorded.append(request)
                    return module.Response(200, json=payload, request=request)

                with patch.object(transport.AsyncClient, "send", side_effect=send):
                    reply = await llm.bind_tools([weather]).ainvoke([HumanMessage(content=[
                        {"type": "text", "text": "hi"},
                        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,aW1hZ2U="}},
                    ])])
                self.assertEqual(reply.text, "OK")
                self.assertEqual(requests[0].url.path, expected_path)
                body = json.loads(requests[0].content)
                self.assertTrue(body.get("tools"))
                if provider == "google_genai":
                    self.assertEqual(body["generationConfig"]["temperature"], 0)
                    self.assertEqual(requests[0].headers["x-goog-api-key"], "test-secret")
                    self.assertEqual(body["contents"][0]["parts"][1]["inlineData"]["data"], "aW1hZ2U=")
                else:
                    self.assertEqual(body["temperature"], 0)
                    image = body["messages"][0]["content"][1]
                    if provider == "anthropic":
                        self.assertEqual(image["source"]["data"], "aW1hZ2U=")
                    else:
                        self.assertEqual(image["image_url"]["url"], "data:image/jpeg;base64,aW1hZ2U=")

    def test_disable_temperature_and_old_config(self):
        for provider in ("openai", "google_genai", "anthropic"):
            llm = build_chat_model({
                "provider": provider, "model": "test-model", "api_key": "test-secret", "use_temperature": False,
            }, timeout=12)
            self.assertIsNone(llm.temperature)
        self.assertEqual(type(build_chat_model({"model": "old", "api_key": "secret"}, timeout=12)).__name__, "ChatOpenAI")

    def test_agent_rebuilds_and_tools_can_be_disabled(self):
        from app.modules.qqbot.core.ai_chat import QqBotAiChat

        chat = QqBotAiChat(tool_provider=lambda: [], config_provider=AsyncMock())
        config = {"model": "test-model", "api_key": "test-secret", "tools_enabled": False}
        with patch("app.modules.qqbot.core.ai_chat.create_agent") as create:
            chat._get_agent(config)
            chat._get_agent(config)
            self.assertEqual(create.call_count, 1)
            self.assertEqual(create.call_args.args[1], [])
            previous_memory = chat._checkpointer
            chat._get_agent({**config, "provider": "anthropic"})
            self.assertEqual(create.call_count, 2)
            self.assertIsNot(previous_memory, chat._checkpointer)


if __name__ == "__main__":
    unittest.main()
