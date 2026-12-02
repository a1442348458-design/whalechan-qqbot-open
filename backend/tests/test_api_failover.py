"""独立执行：python -m unittest discover -s tests -p test_api_failover.py。"""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from langchain_core.messages import AIMessage, HumanMessage

from app.utils import model_failover
from app.utils.api_profiles import resolve_api_profiles
from app.utils.crypto_util import CryptoUtil
from app.utils.model_failover import FailoverChatModel, profile_health


def profile(identity, **kwargs):
    return {"id": identity, "name": identity, "enabled": True, "provider": "openai", "model": "test", "base_url": "https://example.com/v1", "api_key": "test-secret", "temperature": 0.7, "tools_enabled": True, "use_temperature": True, "request_timeout": 5, **kwargs}


class ApiFailoverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        model_failover._health.clear()
        model_failover._last_success = ""

    async def test_failure_switch_cooldown_and_recovery(self):
        first, second = profile("primary"), profile("backup")
        bad = SimpleNamespace(ainvoke=AsyncMock(side_effect=TimeoutError))
        good = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="backup OK")))
        router = FailoverChatModel(candidates=[first, second])
        with patch.object(FailoverChatModel, "_model", side_effect=lambda p: bad if p["id"] == "primary" else good):
            self.assertEqual((await router.ainvoke("hello")).text, "backup OK")
            self.assertEqual((await router.ainvoke("hello again")).text, "backup OK")
        self.assertEqual(bad.ainvoke.await_count, 1)
        self.assertEqual(profile_health(first)["health"], "cooldown")
        self.assertEqual(model_failover.last_success_profile(), "backup")
        model_failover._health[model_failover.profile_key(first)]["retry_at"] = 0
        with patch.object(FailoverChatModel, "_model", return_value=good):
            await router.ainvoke("retry recovered primary")
        self.assertEqual(model_failover.last_success_profile(), "primary")

    async def test_all_failed_redacts_secrets_and_empty_reply_fails_over(self):
        router = FailoverChatModel(candidates=[profile("a"), profile("b")])
        bad = SimpleNamespace(ainvoke=AsyncMock(side_effect=RuntimeError("key=test-secret")))
        with patch.object(FailoverChatModel, "_model", return_value=bad), self.assertRaises(RuntimeError) as error:
            await router.ainvoke("hello")
        self.assertNotIn("test-secret", str(error.exception))
        model_failover._health.clear()
        empty = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="")))
        good = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="OK")))
        with patch.object(FailoverChatModel, "_model", side_effect=[empty, good]):
            self.assertEqual((await router.ainvoke("hello")).text, "OK")

    async def test_failover_does_not_reexecute_agent_tools(self):
        from langchain.agents import create_agent

        calls = []

        def record_action(value: str) -> str:
            """Record an action exactly once."""
            calls.append(value)
            return "recorded"

        primary = SimpleNamespace(ainvoke=AsyncMock(side_effect=[
            AIMessage(content="", tool_calls=[{"name": "record_action", "args": {"value": "one"}, "id": "call1", "type": "tool_call"}]),
            TimeoutError(),
        ]))
        backup = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="done")))
        router = FailoverChatModel(candidates=[profile("a"), profile("b")])
        with patch.object(FailoverChatModel, "_model", side_effect=lambda p: primary if p["id"] == "a" else backup):
            result = await create_agent(router, [record_action]).ainvoke({"messages": [HumanMessage(content="record")]})
        self.assertEqual(calls, ["one"])
        self.assertEqual(result["messages"][-1].text, "done")

    async def test_backup_tool_history_error_remains_detectable(self):
        from app.modules.qqbot.core.ai_chat import QqBotAiChat

        primary_error = RuntimeError("429 RESOURCE_EXHAUSTED")
        backup_error = RuntimeError("Error code: 400 insufficient tool messages following tool_calls message")
        primary = SimpleNamespace(ainvoke=AsyncMock(side_effect=primary_error), invoke=MagicMock(side_effect=primary_error))
        backup = SimpleNamespace(ainvoke=AsyncMock(side_effect=backup_error), invoke=MagicMock(side_effect=backup_error))
        router = FailoverChatModel(candidates=[profile("gemini"), profile("deepseek")])
        for asynchronous in (True, False):
            model_failover._health.clear()
            with patch.object(FailoverChatModel, "_model", side_effect=[primary, backup]), self.assertRaises(RuntimeError) as error:
                if asynchronous:
                    await router.ainvoke("hello")
                else:
                    router.invoke("hello")
            self.assertIs(error.exception.__cause__, backup_error)
            self.assertTrue(QqBotAiChat._is_toolcall_state_error(error.exception))

    def test_profile_order_disabled_and_manual_only(self):
        config = {"api_profiles": [profile("a"), profile("disabled", enabled=False), profile("b")], "active_profile_id": "b"}
        resolved = resolve_api_profiles(config)
        self.assertEqual([p["id"] for p in resolved["api_candidates"]], ["b", "a"])
        self.assertEqual(len(resolve_api_profiles({**config, "auto_failover": False})["api_candidates"]), 1)
        self.assertEqual(resolve_api_profiles({"api_profiles": []})["model"], "")
        legacy = resolve_api_profiles(profile("old"))
        self.assertEqual(legacy["active_profile_id"], "legacy")

    def test_profile_migration_roundtrip(self):
        from importlib.util import module_from_spec, spec_from_file_location
        from pathlib import Path

        import sqlalchemy as sa
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        path = Path(__file__).parents[1] / "app/alembic/versions/2026_10_20_1430_c729a84f0e31.py"
        spec = spec_from_file_location("api_profile_migration", path)
        migration = module_from_spec(spec)
        spec.loader.exec_module(migration)
        with sa.create_engine("sqlite://").begin() as connection:
            connection.execute(sa.text("CREATE TABLE qqbot_ai_config (id INTEGER PRIMARY KEY, model VARCHAR(128))"))
            connection.execute(sa.text("INSERT INTO qqbot_ai_config VALUES (1, 'existing')"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                row = connection.execute(sa.text("SELECT model, api_profiles, active_profile_id, auto_failover FROM qqbot_ai_config")).one()
                self.assertEqual(tuple(row), ("existing", None, "", 1))
                migration.downgrade()
            self.assertEqual(connection.execute(sa.text("SELECT model FROM qqbot_ai_config")).scalar(), "existing")

    def test_operation_logs_redact_url_keys(self):
        from app.core.router_class import _redact_sensitive
        redacted = _redact_sensitive({"api_profiles": [{"base_url": "https://proxy.example/v1beta?key=secret", "api_key": "secret"}]})
        self.assertNotIn("secret", repr(redacted))

    async def test_save_profiles_encrypts_keys_and_preserves_unchanged_key(self):
        from app.modules.qqbot.bot.schema import QqBotAiConfigUpdateSchema
        from app.modules.qqbot.bot.service import BotService

        encrypted = CryptoUtil.encrypt("existing-secret")
        old = SimpleNamespace(api_profiles=[profile("a", api_key=encrypted)], active_profile_id="a", enabled=True)
        crud = MagicMock(get_config=AsyncMock(return_value=old), save_config=AsyncMock())
        session = MagicMock()
        session.begin.return_value = AsyncMock()
        session_context = AsyncMock()
        session_context.__aenter__.return_value = session
        data = QqBotAiConfigUpdateSchema(api_profiles=[profile("a", api_key=BotService._mask_key("existing-secret")), profile("b", api_key="new-secret")], active_profile_id="b")
        with patch("app.modules.qqbot.bot.service.async_db_session", return_value=session_context), patch("app.modules.qqbot.bot.service.QqBotAiConfigCRUD", return_value=crud):
            await BotService().save_ai_config(data)
        saved = crud.save_config.call_args.args[0]
        self.assertEqual(saved.api_profiles[0].api_key, encrypted)
        self.assertNotEqual(saved.api_profiles[1].api_key, "new-secret")
        self.assertEqual(CryptoUtil.decrypt_or_keep(saved.api_profiles[1].api_key), "new-secret")
        self.assertEqual(saved.api_key, saved.api_profiles[1].api_key)


if __name__ == "__main__":
    unittest.main()
