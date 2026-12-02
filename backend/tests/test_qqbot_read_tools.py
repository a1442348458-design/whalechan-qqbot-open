"""内置查询工具：范围隔离、真实参数与错误传播。"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.message.websocket.message import GroupMessage, MessageSegment, Sender
from app.modules.message.websocket.service import MessageWebSocketService
from app.modules.qqbot.core.base import AiToolContext, collect_ai_tool_methods
from app.modules.qqbot.core.service import _BuiltinTools


@pytest.fixture
def tools(monkeypatch):
    ctx = SimpleNamespace(is_group=True, group_id=123, user_id=456)
    monkeypatch.setattr("app.modules.qqbot.core.read_tools.get_ai_tool_context", lambda: ctx)
    host = SimpleNamespace(read_conversation_data=AsyncMock())
    return _BuiltinTools(host), host, ctx


def test_inherited_tools_registered(tools):
    methods = collect_ai_tool_methods(tools[0])
    assert {"get_chat_history", "list_group_files", "get_group_notices", "get_group_file_link", "get_current_group_info"} <= methods.keys()


@pytest.mark.asyncio
async def test_group_history_pagination_and_filter(tools):
    tool, host, _ = tools
    host.read_conversation_data.return_value = {"messages": [
        {"message_seq": 12, "time": 2, "raw_message": "hello"},
        {"message_seq": 10, "time": 1, "raw_message": "world"},
    ]}
    result = json.loads(await tool.get_chat_history(count=2, before_seq=20, keyword="hello"))["data"]
    assert result["next_before_seq"] == 10
    assert len(result["messages"]) == 1
    host.read_conversation_data.assert_awaited_once_with("get_group_msg_history", {
        "group_id": 123, "count": 2, "message_seq": 20, "reverse_order": True,
    })


@pytest.mark.asyncio
async def test_private_history_and_group_isolation(tools):
    tool, host, ctx = tools
    ctx.is_group = False
    ctx.group_id = None
    host.read_conversation_data.return_value = {"messages": []}
    await tool.get_chat_history()
    assert host.read_conversation_data.call_args.args[0] == "get_friend_msg_history"
    assert host.read_conversation_data.call_args.args[1]["user_id"] == 456
    host.read_conversation_data.reset_mock()
    with pytest.raises(ValueError, match="群聊"):
        await tool.get_group_notices()
    host.read_conversation_data.assert_not_awaited()


@pytest.mark.asyncio
async def test_files_and_link_params(tools):
    tool, host, _ = tools
    host.read_conversation_data.return_value = {"files": [{"file_id": "f"}], "folders": []}
    await tool.list_group_files(folder_id="folder")
    host.read_conversation_data.assert_awaited_with("get_group_files_by_folder", {"folder_id": "folder", "group_id": 123})
    host.read_conversation_data.return_value = {"url": "https://example.com/file"}
    await tool.get_group_file_link("f", 102)
    host.read_conversation_data.assert_awaited_with("get_group_file_url", {"file_id": "f", "busid": 102, "group_id": 123})


@pytest.mark.asyncio
async def test_bounds_and_errors(tools):
    tool, host, _ = tools
    await tool.get_chat_history(count=101)
    await tool.list_group_files(offset=-1)
    await tool.get_group_notices(limit=51)
    host.read_conversation_data.assert_not_awaited()
    host.read_conversation_data.side_effect = RuntimeError("offline")
    with pytest.raises(RuntimeError, match="offline"):
        await tool.get_group_notices()


@pytest.mark.asyncio
async def test_transport_whitelist_and_failure():
    service = object.__new__(MessageWebSocketService)
    service._send_action = AsyncMock()
    with pytest.raises(ValueError, match="不支持"):
        await service.read_qq_data("delete_group_file", {})
    service._send_action.assert_not_awaited()
    service._send_action.return_value = SimpleNamespace(ok=False, error_text="unsupported")
    with pytest.raises(Exception, match="unsupported"):
        await service.read_qq_data("_get_group_notice", {"group_id": 123})


@pytest.fixture
def group_tools(monkeypatch):
    message = GroupMessage(message_id=20, time=0, user_id=456, self_id=999, raw_message="", message=[], sender=Sender(user_id=456), group_id=123)
    host = SimpleNamespace(read_conversation_data=AsyncMock(), perform_conversation_action=AsyncMock(), send_segments=AsyncMock())
    ctx = AiToolContext(host=host, message=message)
    monkeypatch.setattr("app.modules.qqbot.core.read_tools.get_ai_tool_context", lambda: ctx)
    return _BuiltinTools(host), host, message


@pytest.mark.asyncio
async def test_quoted_message_checks_group_and_forward(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="reply", data={"id": "42"})]
    host.read_conversation_data.return_value = {"group_id": 999, "message_id": 42}
    with pytest.raises(ValueError, match="不属于当前群"):
        await tool.get_quoted_message()
    host.read_conversation_data.side_effect = [
        {"group_id": 123, "message_id": 42, "message": [{"type": "forward", "data": {"id": "abc"}}]},
        {"messages": [{"content": "hello"}]},
    ]
    result = json.loads(await tool.get_quoted_forward())
    assert result["data"]["messages"][0]["content"] == "hello"
    host.read_conversation_data.assert_awaited_with("get_forward_msg", {"message_id": "abc"})


@pytest.mark.asyncio
@pytest.mark.parametrize("card", [False, True])
async def test_direct_forward_needs_no_quote_and_paginates(group_tools, card):
    tool, host, message = group_tools
    segment = {"type": "forward", "data": {"id": "direct-resource"}}
    if card:
        segment = {"type": "json", "data": {"data": json.dumps({"app": "com.tencent.multimsg", "meta": {"detail": {"resid": "direct-resource"}}})}}
    message.message = [MessageSegment(**segment)]
    host.read_conversation_data.return_value = {"messages": [
        {"sender": {"nickname": "用户", "user_id": 222}, "content": [{"type": "text", "data": {"text": str(i)}}]}
        for i in range(4)
    ]}
    result = json.loads(await tool.get_quoted_forward(offset=1, limit=2))["data"]
    assert [row["content"] for row in result["messages"]] == ["1", "2"]
    assert result["messages"][0]["sender"]["user_id"] == "222"
    assert result["next_offset"] == 3 and result["total"] == 4
    host.read_conversation_data.assert_awaited_once_with("get_forward_msg", {"message_id": "direct-resource"})


@pytest.mark.asyncio
async def test_forward_does_not_bypass_quote_group_check(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment("reply", {"id": "42"})]
    host.read_conversation_data.return_value = {"group_id": 999, "message": [{"type": "forward", "data": {"id": "foreign"}}]}
    with pytest.raises(ValueError, match="不属于当前群"):
        await tool.get_quoted_forward()
    host.read_conversation_data.assert_awaited_once_with("get_msg", {"message_id": 42})


def test_forward_parser_ignores_unrelated_or_malformed_cards():
    from app.modules.qqbot.core.forward_input import forward_ids
    assert forward_ids([{"type": "json", "data": {"data": "{broken"}},
                        {"type": "json", "data": {"data": {"app": "other", "meta": {"detail": {"resid": "fake"}}}}},
                        {"type": "forward", "data": "invalid"}]) == []


@pytest.mark.asyncio
async def test_forward_output_marks_media_without_binary_and_bounds_size(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment("forward", {"id": "record"})]
    host.read_conversation_data.return_value = {"messages": [{"content": [
        {"type": "image", "data": {"file": "base64://SECRET_BINARY"}},
        {"type": "forward", "data": {"id": "nested"}},
        {"type": "text", "data": {"text": "x" * 10000}},
    ]}] * 100}
    raw = await tool.get_quoted_forward(limit=50)
    result = json.loads(raw)["data"]
    assert len(raw) < 45000
    assert result["next_offset"] < 50
    assert "SECRET_BINARY" not in raw
    assert "尚未解析图片内容" in raw and "嵌套合并转发" in raw


@pytest.mark.asyncio
async def test_admin_action_requires_permissions_target_and_duration(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="text", data={"text": "禁言 321 10分钟"})]
    host.read_conversation_data.return_value = {"role": "member"}
    with pytest.raises(ValueError, match="管理员"):
        await tool.set_member_mute(321, 600)
    host.perform_conversation_action.assert_not_awaited()
    host.read_conversation_data.return_value = {"role": "admin"}
    with pytest.raises(ValueError, match="时长"):
        await tool.set_member_mute(321, 3600)
    with pytest.raises(ValueError, match="目标"):
        await tool.set_member_mute(322, 600)
    await tool.set_member_mute(321, 600)
    host.perform_conversation_action.assert_awaited_once_with("set_group_ban", {"group_id": 123, "user_id": 321, "duration": 600})


@pytest.mark.asyncio
async def test_poke_requires_explicit_intent_and_target(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="text", data={"text": "你好吗"})]
    with pytest.raises(ValueError, match="明确要求"):
        await tool.poke_user(456)
    message.message = [MessageSegment(type="text", data={"text": "戳 321"})]
    await tool.poke_user(321)
    host.perform_conversation_action.assert_awaited_once_with("group_poke", {"group_id": 123, "user_id": 321})


@pytest.mark.asyncio
async def test_group_management_permissions_and_actions(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="text", data={"text": "开启全员禁言"})]
    host.read_conversation_data.side_effect = [{"role": "admin"}, {"role": "member"}]
    with pytest.raises(ValueError, match="机器人没有"):
        await tool.set_group_whole_mute(True)
    host.perform_conversation_action.assert_not_awaited()
    host.read_conversation_data.side_effect = None
    host.read_conversation_data.return_value = {"role": "admin"}
    with pytest.raises(ValueError, match="明确"):
        await tool.set_group_whole_mute(False)
    await tool.set_group_whole_mute(True)
    host.perform_conversation_action.assert_awaited_with("set_group_whole_ban", {"group_id": 123, "enable": True})
    assert host.read_conversation_data.call_args.args[1]["no_cache"] is True
    message.message = [MessageSegment(type="text", data={"text": "解除全员禁言"})]
    await tool.set_group_whole_mute(False)
    host.perform_conversation_action.assert_awaited_with("set_group_whole_ban", {"group_id": 123, "enable": False})


@pytest.mark.asyncio
async def test_kick_only_explicit_ordinary_member(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="text", data={"text": "踢出 321"})]
    host.read_conversation_data.side_effect = [{"role": "admin"}, {"role": "admin"}, {"role": "admin"}]
    with pytest.raises(ValueError, match="普通成员"):
        await tool.kick_group_member(321)
    host.perform_conversation_action.assert_not_awaited()
    host.read_conversation_data.side_effect = [{"role": "admin"}, {"role": "admin"}, {"role": "member"}]
    await tool.kick_group_member(321)
    host.perform_conversation_action.assert_awaited_once_with("set_group_kick", {"group_id": 123, "user_id": 321, "reject_add_request": False})


@pytest.mark.asyncio
async def test_rename_and_delete_notice_require_exact_text(group_tools):
    tool, host, message = group_tools
    host.read_conversation_data.return_value = {"role": "admin"}
    message.message = [MessageSegment(type="text", data={"text": "修改群名为新名字"})]
    with pytest.raises(ValueError, match="群名"):
        await tool.rename_current_group("别的名字")
    await tool.rename_current_group("新名字")
    host.perform_conversation_action.assert_awaited_with("set_group_name", {"group_id": 123, "group_name": "新名字"})
    message.message = [MessageSegment(type="text", data={"text": "删除公告 abc123"})]
    await tool.delete_group_notice("abc123")
    host.perform_conversation_action.assert_awaited_with("_del_group_notice", {"group_id": 123, "notice_id": "abc123"})


@pytest.mark.asyncio
async def test_share_cards_in_current_conversation(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="text", data={"text": "分享联系人 QQ 321"})]
    host.read_conversation_data.return_value = {"arkJson": '{"app":"com.tencent.contact","meta":{}}'}
    assert "已发送" in await tool.share_contact(321)
    host.read_conversation_data.assert_awaited_with("ArkSharePeer", {"user_id": "321", "phone_number": ""})
    sent = host.send_segments.await_args
    assert json.loads(sent.args[0][0]["data"]["data"])["app"] == "com.tencent.contact"
    assert sent.kwargs == {"group_id": 123, "user_id": None}
    message.message = [MessageSegment(type="text", data={"text": "分享本群"})]
    host.read_conversation_data.return_value = '{"app":"com.tencent.group"}'
    await tool.share_group(123)
    host.read_conversation_data.assert_awaited_with("ArkShareGroup", {"group_id": "123"})
    with pytest.raises(ValueError, match="群号"):
        await tool.share_group(456)


@pytest.mark.asyncio
async def test_share_rejects_bad_card_and_propagates_send_failure(group_tools):
    tool, host, message = group_tools
    message.message = [MessageSegment(type="text", data={"text": "分享本群"})]
    host.read_conversation_data.return_value = "not json"
    with pytest.raises(ValueError, match="格式"):
        await tool.share_group(123)
    host.send_segments.assert_not_awaited()
    host.read_conversation_data.return_value = '{"app":"test"}'
    host.send_segments.side_effect = RuntimeError("发送失败")
    with pytest.raises(RuntimeError, match="发送失败"):
        await tool.share_group(123)


@pytest.mark.asyncio
async def test_share_private_replies_to_requester(monkeypatch):
    message = SimpleNamespace(plain_text="分享联系人 QQ 321", message=[], self_id=999)
    ctx = SimpleNamespace(is_group=False, group_id=None, user_id=456, message=message)
    monkeypatch.setattr("app.modules.qqbot.core.read_tools.get_ai_tool_context", lambda: ctx)
    host = SimpleNamespace(read_conversation_data=AsyncMock(return_value={"ark": '{"app":"test"}'}), send_segments=AsyncMock())
    await _BuiltinTools(host).share_contact(321)
    assert host.send_segments.await_args.kwargs == {"group_id": None, "user_id": 456}
