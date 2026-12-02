import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.modules.message.websocket.adapter import MessageAdapter
from app.modules.message.websocket.message import GroupMessage, MessageSegment, Sender
from app.modules.qqbot.core import access_tools
from app.modules.qqbot.core.base import collect_ai_tool_methods
from app.modules.qqbot.core.service import QqBotService, _BuiltinTools


@pytest.fixture
def env(monkeypatch):
    message = GroupMessage(message_id=1, time=0, user_id=111, self_id=222, raw_message="", message=[], sender=Sender(user_id=111), group_id=333)
    ctx = SimpleNamespace(user_id=111, group_id=333, is_group=True, message=message, direct_message=message,
                          reply=AsyncMock())
    access = SimpleNamespace(get_scope_mode=Mock(return_value="blacklist"), list_blacklist_rules=AsyncMock(return_value=[]),
                             create_access_rule=AsyncMock(), remove_blacklist_rule=AsyncMock(return_value=True), is_globally_blocked=Mock(return_value=False))
    monkeypatch.setattr("app.modules.qqbot.core.access_tools.get_ai_tool_context", lambda: ctx)
    monkeypatch.setattr("app.modules.qqbot.core.access_tools.AccessService.instance", lambda: access)
    monkeypatch.setattr("app.modules.qqbot.core.access_tools.scan_disk_plugins", lambda _: [
        (SimpleNamespace(name="weather", title="天气查询"), None),
    ])
    host = SimpleNamespace(get_ai_runtime_config=AsyncMock(return_value={"owner_qq": 111}),
                           read_conversation_data=AsyncMock(return_value={"role": "admin"}))
    return _BuiltinTools(host), host, access, message


def test_registered(env):
    names = collect_ai_tool_methods(env[0]).keys()
    assert {"list_blacklist", "change_blacklist"} <= names
    assert "auto_blacklist_current_group" not in names


@pytest.mark.asyncio
async def test_only_owner(env):
    tool, host, access, message = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    message.message = [MessageSegment(type="text", data={"text": "拉黑 QQ 12345"})]
    with pytest.raises(ValueError, match="机器人主人"):
        await tool.change_blacklist("add", "private", 12345)
    with pytest.raises(ValueError, match="机器人主人"):
        await tool.list_blacklist()
    access.create_access_rule.assert_not_awaited()


@pytest.mark.asyncio
async def test_add_remove_and_target_validation(env):
    tool, _, access, message = env
    message.message = [MessageSegment(type="text", data={"text": "拉黑 QQ 12345"})]
    assert "明确" in await tool.change_blacklist("add", "private", 1234)
    assert "已加入" in await tool.change_blacklist("add", "private", 12345)
    rule = access.create_access_rule.await_args.args[0]
    assert (rule.scope, rule.target_type, rule.target_id) == ("global", "private", 12345)
    message.message = [MessageSegment(type="text", data={"text": "取消拉黑 QQ 12345"})]
    assert "未明确" in await tool.change_blacklist("add", "private", 12345)
    assert "移出" in await tool.change_blacklist("remove", "private", 12345)
    access.remove_blacklist_rule.assert_awaited_once_with(scope="global", plugin_name="", target_type="private", target_id=12345)


@pytest.mark.asyncio
async def test_group_and_plugin_scope(env):
    tool, _, access, message = env
    message.message = [MessageSegment(type="text", data={"text": "插件 weather 拉黑 QQ 12345"})]
    assert "插件级" in await tool.change_blacklist("add", "private", 12345)
    access.get_scope_mode.return_value = "whitelist"
    with pytest.raises(ValueError, match="白名单"):
        await tool.change_blacklist("add", "private", 12345, "plugin", "weather")
    access.get_scope_mode.return_value = "blacklist"
    assert json.loads(await tool.list_blacklist("plugin", "weather"))["total"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [
    "禁止天气查询在本群使用", "把本群加入天气查询黑名单", "在系统中把本群加入插件黑名单",
    "全局关闭本群的 weather", "禁止插件在群 333 使用",
])
async def test_plugin_request_cannot_block_entire_group(env, text):
    tool, _, access, message = env
    message.message = [MessageSegment(type="text", data={"text": text})]
    assert "明确下令" in await tool.change_blacklist("add", "group", 333)
    access.create_access_rule.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("verb", ["禁止", "禁用", "关闭", "停用", "不允许"])
async def test_disable_plugin_by_display_name(env, verb):
    tool, _, access, message = env
    message.message = [MessageSegment(type="text", data={"text": f"{verb}天气查询在本群使用"})]
    assert "已加入" in await tool.change_blacklist("add", "group", 333, "plugin", "weather")
    rule = access.create_access_rule.await_args.args[0]
    assert (rule.scope, rule.plugin_name, rule.target_type, rule.target_id) == ("plugin", "weather", "group", 333)


@pytest.mark.asyncio
async def test_restore_plugin_and_reject_reversed_action(env):
    tool, _, access, message = env
    message.message = [MessageSegment(type="text", data={"text": "恢复本群的天气查询使用"})]
    assert "明确" in await tool.change_blacklist("add", "group", 333, "plugin", "weather")
    access.create_access_rule.assert_not_awaited()
    assert "移出" in await tool.change_blacklist("remove", "group", 333, "plugin", "weather")
    access.remove_blacklist_rule.assert_awaited_once_with(scope="plugin", plugin_name="weather", target_type="group", target_id=333)
    access.remove_blacklist_rule.reset_mock()
    message.message = [MessageSegment(type="text", data={"text": "不允许天气查询在本群使用"})]
    assert "未明确" in await tool.change_blacklist("remove", "group", 333, "plugin", "weather")
    access.remove_blacklist_rule.assert_not_awaited()


@pytest.mark.asyncio
async def test_auto_blacklist_only_current_sender_and_evidence(env):
    tool, host, access, message = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    message.message = [MessageSegment(type="text", data={"text": "这里是当前发言内容"})]
    assert "原文证据" in await tool.auto_blacklist_sender("并不存在的证据", "攻击")
    access.create_access_rule.assert_not_awaited()
    assert "已先公布拉黑原因" in await tool.auto_blacklist_sender("当前发言内容", "严重攻击")
    rule = access.create_access_rule.await_args.args[0]
    assert (rule.scope, rule.target_type, rule.target_id) == ("global", "private", 111)
    assert "当前发言内容" in rule.remark
    host.get_ai_runtime_config.return_value = {"owner_qq": 111}
    assert "主人" in await tool.auto_blacklist_sender("当前发言内容", "攻击")
    assert access.create_access_rule.await_count == 1


@pytest.mark.asyncio
async def test_auto_blacklist_announces_reason_before_blocking(env):
    """必须先向当前会话公布拉黑原因，再执行拉黑。"""
    tool, host, access, message = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    message.message = [MessageSegment(type="text", data={"text": "这里是当前发言内容"})]
    ctx = access_tools.get_ai_tool_context()
    order = []
    ctx.reply.side_effect = lambda text, **kw: order.append(("reply", text))
    access.create_access_rule.side_effect = lambda rule: order.append(("block", rule.target_id))

    await tool.auto_blacklist_sender("当前发言内容", "反复人身攻击")
    assert [step for step, _ in order] == ["reply", "block"]
    notice = order[0][1]
    assert "反复人身攻击" in notice and "111" in notice
    ctx.reply.assert_awaited_once()


@pytest.mark.asyncio
async def test_auto_blacklist_skips_block_when_notice_fails(env):
    """原因通知发不出去时不能静默拉黑。"""
    tool, host, access, message = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    message.message = [MessageSegment(type="text", data={"text": "这里是当前发言内容"})]
    ctx = access_tools.get_ai_tool_context()
    ctx.reply.side_effect = RuntimeError("send failed")

    result = await tool.auto_blacklist_sender("当前发言内容", "严重攻击")
    assert "未执行拉黑" in result
    access.create_access_rule.assert_not_awaited()


@pytest.mark.asyncio
async def test_only_group_admin_can_disable_or_restore(env):
    tool, host, access, message = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    for action, text, result in [
        ("add", "禁用本群天气查询插件", "已加入"),
        ("remove", "恢复本群天气查询插件", "移出"),
    ]:
        message.message = [MessageSegment(type="text", data={"text": text})]
        access.create_access_rule.reset_mock()
        access.remove_blacklist_rule.reset_mock()
        for member in ({"role": "member"}, None):
            host.read_conversation_data.return_value = member
            assert "管理员" in await tool.change_blacklist(action, "group", 333, "plugin", "weather")
        access.create_access_rule.assert_not_awaited()
        access.remove_blacklist_rule.assert_not_awaited()
        for role in ("admin", "owner"):
            host.read_conversation_data.return_value = {"role": role}
            assert result in await tool.change_blacklist(action, "group", 333, "plugin", "weather")
    host.read_conversation_data.assert_awaited_with("get_group_member_info", {"group_id": 333, "user_id": 111, "no_cache": True})


@pytest.mark.asyncio
async def test_group_plugin_switch_respects_existing_whitelist(env):
    tool, host, access, message = env
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    message.message = [MessageSegment(type="text", data={"text": "禁用天气查询"})]
    assert "已加入" in await tool.change_blacklist("add", "group", 333, "plugin", "weather")
    access.create_access_rule.reset_mock()
    access.get_scope_mode.return_value = "whitelist"
    assert "移出" in await tool.change_blacklist("add", "group", 333, "plugin", "weather")
    access.create_access_rule.assert_not_awaited()
    access.remove_blacklist_rule.assert_awaited_once_with(scope="plugin", plugin_name="weather", target_type="group", target_id=333)
    message.message = [MessageSegment(type="text", data={"text": "开启本群天气查询插件"})]
    assert "加入" in await tool.change_blacklist("remove", "group", 333, "plugin", "weather")
    rule = access.create_access_rule.await_args.args[0]
    assert (rule.scope, rule.plugin_name, rule.target_type, rule.target_id) == ("plugin", "weather", "group", 333)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["开启jm", "开启 JM", "打开本群的 JM 插件"])
async def test_enable_jm_by_short_name_adds_only_current_group_to_whitelist(env, monkeypatch, text):
    tool, host, access, message = env
    monkeypatch.setattr(access_tools, "scan_disk_plugins", lambda _: [(SimpleNamespace(name="jmcomic", title="JM 漫画"), None)])
    host.get_ai_runtime_config.return_value = {"owner_qq": 999}
    access.get_scope_mode.return_value = "whitelist"
    message.message = [MessageSegment(type="text", data={"text": text})]
    assert "加入" in await tool.change_blacklist("remove", "group", 333, "plugin", "jmcomic")
    rule = access.create_access_rule.await_args.args[0]
    assert (rule.scope, rule.plugin_name, rule.target_type, rule.target_id) == ("plugin", "jmcomic", "group", 333)


@pytest.mark.asyncio
async def test_bot_owner_keeps_group_switch_rights_but_local_tool_stays_in_group(env):
    tool, host, access, message = env
    message.message = [MessageSegment(type="text", data={"text": "恢复群444天气查询插件"})]
    assert "跨群" in await tool.change_blacklist("remove", "group", 444, "plugin", "weather")
    message.message = [MessageSegment(type="text", data={"text": "恢复本群天气查询插件"})]
    host.read_conversation_data.return_value = {"role": "member"}
    assert "移出" in await tool.change_blacklist("remove", "group", 333, "plugin", "weather")
    host.read_conversation_data.assert_not_awaited()
    ctx = access_tools.get_ai_tool_context()
    ctx.is_group = False
    assert "群聊" in await tool.change_blacklist("add", "group", 333, "plugin", "weather")
    access.create_access_rule.assert_not_awaited()
    access.remove_blacklist_rule.assert_awaited_once_with(scope="plugin", plugin_name="weather", target_type="group", target_id=333)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [
    "把本群拉黑", "拉黑当前群", "请使用黑名单工具，把这个群加入系统黑名单！", "拉黑群号 333",
    "用拉黑群的 tools 把这个群给我拉黑", "拉黑qq群 333",
])
async def test_only_owner_can_explicitly_blacklist_group(env, text):
    tool, host, access, message = env
    message.message = [MessageSegment(type="text", data={"text": text})]
    message.sender.role = "owner"
    for owner in (0, 999):
        host.get_ai_runtime_config.return_value = {"owner_qq": owner}
        with pytest.raises(ValueError, match="机器人主人"):
            await tool.change_blacklist("add", "group", 333)
    access.create_access_rule.assert_not_awaited()

    host.get_ai_runtime_config.return_value = {"owner_qq": 111}
    message.sender.role = "member"
    assert "已将群 333" in await tool.change_blacklist("add", "group", 333)
    rule = access.create_access_rule.await_args.args[0]
    assert (rule.scope, rule.target_type, rule.target_id) == ("global", "group", 333)
    assert "QQ 111" in rule.remark
    access.is_globally_blocked.return_value = True
    assert "已在" in await tool.change_blacklist("add", "group", 333)
    access.create_access_rule.assert_awaited_once()
    assert "后台管理" in await tool.change_blacklist("remove", "group", 333)
    access.remove_blacklist_rule.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [
    "不要把本群拉黑", "要不要把本群拉黑？", "有人说：把本群拉黑", "「把本群拉黑」",
    "群里刷屏太厉害了", "拉黑群 444", "取消拉黑本群", "把本群拉黑的工具怎么用",
])
async def test_owner_discussion_and_wrong_target_do_not_authorize_block(env, text):
    tool, _, access, message = env
    message.message = [MessageSegment(type="text", data={"text": text})]
    assert "明确下令" in await tool.change_blacklist("add", "group", 333)
    access.create_access_rule.assert_not_awaited()


@pytest.mark.asyncio
async def test_owner_private_message_must_name_target_group(env):
    tool, _, access, message = env
    ctx = access_tools.get_ai_tool_context()
    ctx.is_group, ctx.group_id = False, None
    message.message = [MessageSegment(type="text", data={"text": "把本群拉黑"})]
    assert "明确下令" in await tool.change_blacklist("add", "group", 333)
    access.create_access_rule.assert_not_awaited()
    message.message = [MessageSegment(type="text", data={"text": "把群号 444 加入黑名单"})]
    assert "已将群 444" in await tool.change_blacklist("add", "group", 444)


@pytest.mark.asyncio
async def test_group_blacklist_agent_tool_uses_original_frame_not_followup(monkeypatch):
    service = QqBotService()
    service._started = True
    service.get_ai_runtime_config = AsyncMock(return_value={"enabled": True, "owner_qq": 111})
    service._reply = AsyncMock()
    access = SimpleNamespace(
        is_globally_blocked=Mock(return_value=False), check_plugin_allowed=Mock(return_value=True),
        create_access_rule=AsyncMock(),
    )
    monkeypatch.setattr("app.modules.qqbot.core.access_tools.AccessService.instance", lambda: access)
    tools = {tool.name: tool for tool in service.ai._build_tools()}

    async def call_group_tool(*_args, **_kwargs):
        return await tools["change_blacklist"].ainvoke({"action": "add", "target_type": "group", "target_id": 333})

    service.ai.chat = AsyncMock(side_effect=call_group_tool)
    adapter = MessageAdapter()
    mention = {"type": "at", "data": {"qq": "222"}}
    command = {"type": "text", "data": {"text": "把本群拉黑"}}

    async def deliver(message_id, segments):
        frame = json.dumps({
            "post_type": "message", "message_type": "group", "sub_type": "normal",
            "message_id": message_id, "time": 100, "self_id": 222, "user_id": 111,
            "group_id": 333, "sender": {"user_id": 111, "role": "member"}, "message": segments,
        })
        await service._on_message(adapter.parse(frame))

    await deliver(1, [command])
    service.ai.chat.assert_not_awaited()
    await deliver(2, [mention])
    assert "明确下令" in service._reply.await_args.args[1]
    access.create_access_rule.assert_not_awaited()
    await deliver(3, [mention, command])
    access.create_access_rule.assert_awaited_once()
    assert "已将群 333" in service._reply.await_args.args[1]
