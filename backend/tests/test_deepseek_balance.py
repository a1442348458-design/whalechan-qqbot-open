from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.modules.qqbot.core.base import PluginMeta, collect_ai_tool_methods, collect_command_methods
from qq_plugins.deepseek_balance.plugin import DeepSeekBalancePlugin


@pytest.mark.asyncio
async def test_balance_selection_and_auth(monkeypatch):
    profiles = [
        {"id": "proxy", "base_url": "https://proxy.example/v1", "api_key": "proxy-key"},
        {"id": "ds", "name": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "api_key": "ds-key"},
    ]
    host = SimpleNamespace(get_ai_runtime_config=AsyncMock(return_value={
        "owner_qq": 1, "active_profile_id": "proxy", "api_profiles": profiles,
    }))
    plugin = DeepSeekBalancePlugin(PluginMeta(), SimpleNamespace(host=host))
    ctx = SimpleNamespace(host=host, user_id=2, args_text="")
    requests = []

    def handler(request):
        requests.append(request)
        assert str(request.url) == "https://api.deepseek.com/user/balance"
        assert request.headers["Authorization"] == "Bearer ds-key"
        return httpx.Response(200, json={"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": "12.34", "granted_balance": "2.00", "topped_up_balance": "10.34"},
        ]})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    result = await plugin.cmd_balance(ctx)
    assert "12.34" in result and "2.00" in result and "10.34" in result
    assert "ds-key" not in result
    ctx.args_text = "proxy"
    assert "未找到唯一" in await plugin.cmd_balance(ctx)
    assert len(requests) == 1
    assert "deepseek余额" in collect_command_methods(plugin)
    assert "query_deepseek_balance" in collect_ai_tool_methods(plugin)
    assert "deepseek消费" in collect_command_methods(plugin)
    assert "query_deepseek_usage" in collect_ai_tool_methods(plugin)


@pytest.mark.asyncio
@pytest.mark.parametrize("status,payload,expected", [
    (401, {"error": "secret-key"}, "密钥无效"),
    (429, {}, "过于频繁"),
    (500, {}, "查询失败"),
    (200, {"is_available": True, "balance_infos": [{}]}, "数据异常"),
])
async def test_balance_errors(monkeypatch, status, payload, expected):
    host = SimpleNamespace(get_ai_runtime_config=AsyncMock(return_value={
        "owner_qq": 1, "base_url": "https://api.deepseek.com", "api_key": "secret-key",
    }))
    plugin = DeepSeekBalancePlugin(PluginMeta(), SimpleNamespace(host=host))
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json=payload))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=transport, **kw))
    result = await plugin.cmd_balance(SimpleNamespace(host=host, user_id=1, args_text=""))
    assert expected in result
    assert "secret-key" not in result
