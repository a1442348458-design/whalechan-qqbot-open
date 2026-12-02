"""在当前 QQ 消息和群聊范围内解析头像目标。"""

import re

from .base import MessageSourceContext

_QQ_ID = re.compile(r"[1-9][0-9]{0,11}")


async def resolve_avatar_user(ctx: MessageSourceContext, name: str = "") -> str:
    targets = {
        qq for segment in ctx.message.message if segment.type == "at"
        if _QQ_ID.fullmatch(qq := str(segment.data.get("qq", ""))) and qq != str(ctx.message.self_id)
    }
    if len(targets) > 1:
        raise ValueError("这条消息 @ 了多位成员，请重新发送请求并只 @ 要找的那一位。")

    name = name.strip()
    if name:
        if not ctx.is_group or not ctx.group_id:
            raise ValueError("按昵称查头像需要在目标所在的群聊中使用。")
        try:
            matches = await ctx.host.find_group_members(ctx.group_id, name)
        except Exception as exc:
            raise ValueError("查询群成员失败，请稍后再试，或直接 @ 要找的人。") from exc
        if not matches:
            raise ValueError("本群未找到这个名字，请检查昵称、群名片，或直接 @ 对方。")
        if len(matches) > 1:
            raise ValueError("有多位群友匹配这个名字，请直接 @ 要找的那一位。")
        user_id = str(matches[0]["user_id"])
        if not _QQ_ID.fullmatch(user_id):
            raise ValueError("没有找到有效的目标 QQ。")
        return user_id

    if not targets:
        raise ValueError("请 @ 要找的人，或提供对方在当前群的昵称或群名片。")
    return targets.pop()


def qq_avatar_url(user_id: str) -> str:
    return f"https://q1.qlogo.cn/g?b=qq&nk={user_id}&s=640"
