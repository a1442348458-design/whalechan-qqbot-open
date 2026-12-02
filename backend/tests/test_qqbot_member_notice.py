"""群成员通知走真实通知入口，发送与外部查询使用替身。"""

import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.modules.message.websocket.message import NoticeMessage
from app.modules.qqbot.core.loader import resolve_plugin_dir
from app.modules.qqbot.core.service import QqBotService


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("notice_type", "sub_type", "user_id", "blocked", "expected"),
    [
        ("group_increase", "approve", 123, False, "欢迎"),
        ("group_decrease", "leave", 123, False, "不跟我们玩了"),
        ("group_decrease", "kick", 123, False, "不跟我们玩了"),
        ("group_increase", "invite", 999, False, None),
        ("group_decrease", "kick_me", 999, False, None),
        ("group_increase", "approve", 123, True, None),
        ("group_decrease", "leave", 123, True, None),
        ("group_ban", "ban", 123, False, None),
        ("group_increase", "approve", 0, False, None),
    ],
)
async def test_member_notice(notice_type, sub_type, user_id, blocked, expected):
    host = SimpleNamespace(
        _started=True,
        join_review=SimpleNamespace(handle_notice=AsyncMock()),
        send_segments=AsyncMock(),
        get_stranger_nickname=AsyncMock(return_value="小鱼"),
    )
    message = NoticeMessage(time=0, self_id=999, notice_type=notice_type,
                            sub_type=sub_type, group_id=456, user_id=user_id)
    with patch("app.modules.qqbot.core.service.AccessService.instance") as access:
        access.return_value.is_globally_blocked.return_value = blocked
        await QqBotService._on_notice(host, message)
    host.join_review.handle_notice.assert_awaited_once_with(message)
    if expected is None:
        host.send_segments.assert_not_awaited()
        return
    segments = host.send_segments.call_args.args[0]
    assert host.send_segments.call_args.kwargs == {"group_id": 456}
    assert expected in next(seg["data"]["text"] for seg in segments if seg["type"] == "text")
    emoji = "happy" if notice_type == "group_increase" else "cry"
    image_path = resolve_plugin_dir() / "ai_emoji" / "assets" / "whale_chan_v1" / f"whale_v1_{emoji}.png"
    assert segments[-1] == {"type": "image", "data": {"file": "base64://" + base64.b64encode(image_path.read_bytes()).decode()}}
    if notice_type == "group_increase":
        assert segments[0] == {"type": "at", "data": {"qq": "123"}}
    else:
        assert "小鱼（123）" in segments[0]["data"]["text"]


@pytest.mark.asyncio
@pytest.mark.parametrize("nickname", ["", RuntimeError("lookup failed")])
async def test_leave_notice_survives_missing_nickname(nickname):
    host = SimpleNamespace(
        _started=True,
        join_review=SimpleNamespace(handle_notice=AsyncMock()),
        send_segments=AsyncMock(),
        get_stranger_nickname=AsyncMock(),
    )
    if isinstance(nickname, Exception):
        host.get_stranger_nickname.side_effect = nickname
    else:
        host.get_stranger_nickname.return_value = nickname
    with patch("app.modules.qqbot.core.service.AccessService.instance") as access:
        access.return_value.is_globally_blocked.return_value = False
        await QqBotService._on_notice(host, NoticeMessage(
            time=0, self_id=999, notice_type="group_decrease", sub_type="leave", group_id=456, user_id=123,
        ))
    assert host.send_segments.call_args.args[0][0]["data"]["text"] == "123不跟我们玩了。"
