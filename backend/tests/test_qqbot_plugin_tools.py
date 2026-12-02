"""内置 AI 工具「manage_plugin」：让机器人主人通过聊天开关插件。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.modules.qqbot.core.base import collect_ai_tool_methods
from app.modules.qqbot.core.service import _BuiltinTools


def _row(name, title, *, enabled=True, as_tool=True, loaded=True, tools=()):
    return {
        "name": name,
        "title": title,
        "enabled": enabled,
        "as_tool": as_tool,
        "loaded": loaded,
        "tools": [{"name": tool} for tool in tools],
    }


@pytest.fixture
def env(monkeypatch):
    ctx = SimpleNamespace(user_id=1442348458, group_id=333, is_group=True)
    rows = [
        _row("pictures", "我要图图", enabled=False, as_tool=False, tools=["search_pictures"]),
        _row("weather", "天气查询"),
    ]
    service = SimpleNamespace(
        list_plugins=Mock(return_value=rows),
        update_plugin_state=AsyncMock(),
        reload_plugin=AsyncMock(),
    )
    rules = [{"target_type": "group", "target_id": 333, "remark": "旧规则"}]
    access = SimpleNamespace(
        list_blacklist_rules=AsyncMock(return_value=rules),
        create_access_rule=AsyncMock(),
        remove_blacklist_rule=AsyncMock(return_value=True),
    )
    host = SimpleNamespace(get_ai_runtime_config=AsyncMock(return_value={"owner_qq": 1442348458}))
    monkeypatch.setattr("app.modules.qqbot.core.plugin_tools.get_ai_tool_context", lambda: ctx)
    monkeypatch.setattr("app.modules.qqbot.plugin.service.PluginService.instance", lambda: service)
    monkeypatch.setattr("app.modules.qqbot.core.plugin_tools.AccessService.instance", lambda: access)
    return _BuiltinTools(host), host, service, rows, ctx, access


def test_registered(env):
    names = collect_ai_tool_methods(env[0]).keys()
    assert "manage_plugin" in names


async def test_only_owner(env):
    tool, host, service, rows, ctx, access = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    result = await tool.manage_plugin("enable", "图图")
    assert "主人" in result
    service.update_plugin_state.assert_not_awaited()


async def test_group_enable_delegates_to_local_access_rule(env, monkeypatch):
    tool, _, service, rows, ctx, _ = env
    rows.append(_row("jmcomic", "JM 漫画"))
    ctx.direct_message = SimpleNamespace(plain_text="开启jm")
    local = AsyncMock(return_value="已将本群加入名单")
    monkeypatch.setattr(tool, "change_blacklist", local)
    assert await tool.manage_plugin("enable", "JM") == "已将本群加入名单"
    local.assert_awaited_once_with("remove", "group", 333, "plugin", "jmcomic")
    service.update_plugin_state.assert_not_awaited()


async def test_enable_plugin_turns_on_tools_too(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("enable", "图图")
    assert "已开启" in result
    calls = service.update_plugin_state.await_args_list
    assert calls[0].kwargs == {"enabled": True}
    assert calls[1].kwargs == {"as_tool": True}


async def test_enable_unloaded_plugin_reloads_first(env):
    tool, host, service, rows, ctx, access = env
    target = _row("weather", "天气查询", enabled=False, as_tool=False, loaded=False)

    async def reload(name):
        target["loaded"] = True

    service.list_plugins.return_value = [target]
    service.reload_plugin.side_effect = reload
    result = await tool.manage_plugin("enable", "天气")
    service.reload_plugin.assert_awaited_once_with("weather")
    service.update_plugin_state.assert_awaited_once_with("weather", enabled=True)
    assert "已开启" in result


async def test_disable_plugin(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("disable", "天气")
    assert "已关闭" in result
    service.update_plugin_state.assert_awaited_once_with("weather", enabled=False)


async def test_already_in_state(env):
    tool, host, service, rows, ctx, access = env
    assert "已经是关闭状态" in await tool.manage_plugin("disable", "图图")
    assert "已经是开启状态" in await tool.manage_plugin("enable", "天气")
    service.update_plugin_state.assert_not_awaited()


async def test_ambiguous_and_missing(env):
    tool, host, service, rows, ctx, access = env
    rows.append(_row("weather_extra", "天气小助手"))
    assert "匹配到多个" in await tool.manage_plugin("enable", "天气")
    assert "没有找到" in await tool.manage_plugin("enable", "不存在的插件")


async def test_list_shows_disabled(env):
    tool, host, service, rows, ctx, access = env
    data = json.loads(await tool.manage_plugin("list"))
    assert data["total"] == 2
    assert data["disabled"][0]["name"] == "pictures"
    assert {item["name"] for item in data["enabled"]} == {"weather"}


async def test_list_shows_scope_mode_and_rule_count(env):
    tool, host, service, rows, ctx, access = env
    data = json.loads(await tool.manage_plugin("list"))
    assert data["plugins"][0]["name"] == "pictures"
    assert data["plugins"][0]["scope_mode"] == "blacklist"
    assert data["plugins"][0]["rule_count"] == 1


async def test_set_mode(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("set_mode", "图图", mode="白名单")
    assert "白名单" in result
    service.update_plugin_state.assert_awaited_once_with("pictures", scope_mode="whitelist")


async def test_set_mode_same_mode_is_noop(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("set_mode", "图图", mode="黑名单")
    assert "已经是黑名单" in result
    service.update_plugin_state.assert_not_awaited()


async def test_add_rule_switches_to_whitelist(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("加入白名单", "图图", "群", 555)
    assert "白名单模式" in result
    service.update_plugin_state.assert_awaited_once_with("pictures", scope_mode="whitelist")
    data = access.create_access_rule.await_args.args[0]
    assert (data.scope, data.plugin_name, data.target_type, data.target_id) == ("plugin", "pictures", "group", 555)
    assert "主人 1442348458" in data.remark


async def test_add_rule_current_group_fallback(env):
    tool, host, service, rows, ctx, access = env
    await tool.manage_plugin("add_rule", "天气", "群", 0)
    data = access.create_access_rule.await_args.args[0]
    assert data.target_id == 333


async def test_add_rule_blacklist_keeps_mode(env):
    tool, host, service, rows, ctx, access = env
    await tool.manage_plugin("add_rule", "天气", "private", 123)
    service.update_plugin_state.assert_not_awaited()
    data = access.create_access_rule.await_args.args[0]
    assert (data.target_type, data.target_id) == ("private", 123)


async def test_remove_rule(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("remove_rule", "图图", "群", 333)
    assert "已把" in result
    access.remove_blacklist_rule.assert_awaited_once_with(
        scope="plugin", plugin_name="pictures", target_type="group", target_id=333
    )


async def test_remove_rule_not_found(env):
    tool, host, service, rows, ctx, access = env
    access.remove_blacklist_rule.return_value = False
    result = await tool.manage_plugin("解除", "图图", "群", 333)
    assert "不在" in result


async def test_rules(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("rules", "图图")
    assert "黑名单模式" in result and "group=333" in result


async def test_rules_empty(env):
    tool, host, service, rows, ctx, access = env
    access.list_blacklist_rules.return_value = []
    result = await tool.manage_plugin("名单", "天气")
    assert "没有名单条目" in result


async def test_non_owner_cannot_manage_rules(env):
    tool, host, service, rows, ctx, access = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    result = await tool.manage_plugin("add_rule", "图图", "群", 555)
    assert "主人" in result
    access.create_access_rule.assert_not_awaited()
    service.update_plugin_state.assert_not_awaited()


async def test_invalid_target_type(env):
    tool, host, service, rows, ctx, access = env
    result = await tool.manage_plugin("add_rule", "图图", "部门", 5)
    assert "target_type" in result
    access.create_access_rule.assert_not_awaited()


async def test_add_rule_duplicate_returns_friendly_error(env):
    from app.core.exceptions import CustomException

    tool, host, service, rows, ctx, access = env
    access.create_access_rule.side_effect = CustomException(msg="该群（555）已在名单中，无需重复添加")
    result = await tool.manage_plugin("add_rule", "图图", "群", 555)
    assert "已在名单中" in result
