"""伪造聊天记录插件：把多条消息打包成「聊天记录」（合并转发）形式发送。

实现来源：参考 `Eridanus <https://github.com/AOrbitron/Eridanus>`_ 的
``message_forward_faker`` 插件（MIT 协议），适配到本框架。

核心机制：NapCat / OneBot 11 的「合并转发」能力——把多个 ``node``（伪造的
「发送者 + 消息内容」）打包成一个可点开的聊天记录卡片发出，对应 action 为
``send_group_forward_msg`` / ``send_private_forward_msg``。

命令用法::

    #伪造 123456 你好呀 | 654321 你也好呀
    #伪造帮助

    - 每个消息段用 ``|`` 或 ``｜`` 分隔，段格式为「QQ号 消息内容」；
    - 内容里可直接放图片链接（http...jpg/png/gif），会自动转成图片消息段；
    - 昵称优先取群成员昵称（群聊），否则用在线查询 API 兜底，再否则显示「用户{QQ号}」。

AI 工具（需插件「作为工具」开关开启）：
- ``fake_chat_record(content)``  由 AI 按用户意图伪造聊天记录并发送到当前会话。
"""

import re

import httpx

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context

# 昵称兜底查询 API（与 Eridanus 同款；失败则回退到「用户{QQ号}」）
_QQ_NAME_API = "http://api.mmp.cc/api/qqname?qq={qq}"

# 图片链接匹配（带捕获组，split 时保留分隔符本身）
_IMG_URL_RE = re.compile(r"(https?://[^\s]+?\.(?:jpg|jpeg|png|gif|bmp))", re.IGNORECASE)

# 消息段之间的分隔符（全角/半角竖线）
_SEPARATOR_RE = re.compile(r"[|｜]+")


class FakeMessagePlugin(QQPlugin):
    """伪造聊天记录插件"""

    @command("伪造", help="伪造聊天记录", usage="#伪造 QQ号 内容 | QQ号 内容")
    async def cmd_fake(self, ctx: CommandContext) -> str | None:
        if not ctx.args_text:
            await ctx.reply("用法：#伪造 QQ号 内容 | QQ号 内容 | ...\n（段用 | 分隔，输入 #伪造帮助 查看详情）")
            return None

        nodes = await self._parse_text(ctx, ctx.args_text)
        if not nodes:
            await ctx.reply("没有解析到有效内容，请检查格式：#伪造 QQ号 内容 | QQ号 内容")
            return None

        try:
            await ctx.reply_forward(nodes)
        except Exception as e:  # noqa: BLE001
            logger.exception("伪造消息发送失败 | {}", e)
            await ctx.reply(f"发送失败：{e}")
        return None

    @command("伪造帮助", help="伪造聊天记录说明", usage="#伪造帮助")
    async def cmd_help(self, ctx: CommandContext) -> str:
        return (
            "伪造聊天记录用法：\n"
            "#伪造 QQ号 内容 | QQ号 内容 | ...\n\n"
            "- 每个消息段之间用 | 分隔\n"
            "- 段格式「QQ号 消息内容」\n"
            "- 内容里可放图片链接（自动变成图片）\n"
            "例：#伪造 123 看我的照片https://x.com/a.jpg | 456 好看！"
        )

    # ── AI 工具 ──

    @ai_tool(
        name="fake_chat_record",
        description=(
            "伪造一条聊天记录（合并转发消息）发送到当前会话，制造「多人对话」效果。"
            "参数 content：对话内容，多段用竖线 | 分隔，每段格式「QQ号 消息内容」，"
            "例如「123456 你好呀 | 654321 你也好」。"
        ),
    )
    async def tool_fake_record(self, content: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        nodes = await self._parse_text(ctx, content)
        if not nodes:
            return "内容格式不正确，应为「QQ号 内容 | QQ号 内容」（多段用 | 分隔）"
        try:
            await ctx.reply_forward(nodes)
        except Exception as e:  # noqa: BLE001
            logger.exception("伪造消息发送失败 | {}", e)
            return f"发送失败：{e}"
        return "已发送伪造聊天记录"

    # ── 解析 ──

    async def _parse_text(self, ctx: CommandContext, text: str) -> list[dict]:
        """把「QQ号 内容 | QQ号 内容」文本解析为合并转发节点列表。"""
        nodes: list[dict] = []
        for part in _SEPARATOR_RE.split(text):
            part = part.strip()
            if not part:
                continue
            match = re.match(r"^(\d+)(?:\s+|$)", part)
            if not match:
                continue
            user_id = match.group(1)
            content_text = part[len(match.group(0)) :].strip()
            if not content_text:
                continue

            nickname = await self._resolve_nickname(ctx, int(user_id))
            nodes.append(
                {
                    "user_id": user_id,
                    "nickname": nickname,
                    "content": self._build_content(content_text),
                },
            )
        return nodes

    async def _resolve_nickname(self, ctx: CommandContext, user_id: int) -> str:
        """昵称获取优先级：群成员昵称 > 在线查询 API > 用户{QQ号}。"""
        if ctx.is_group and ctx.group_id:
            name = await ctx.group_member_nickname(ctx.group_id, user_id)
            if name:
                return name
        name = await self._query_qq_name(user_id)
        return name or f"用户{user_id}"

    @staticmethod
    async def _query_qq_name(user_id: int) -> str:
        """在线查询 QQ 昵称（兜底；失败返回空串）。"""
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                resp = await client.get(_QQ_NAME_API.format(qq=user_id))
                if resp.status_code == 200:
                    data = resp.json()
                    name = (data.get("data") or {}).get("name")
                    if data.get("code") == 200 and name:
                        return str(name)
        except Exception as e:  # noqa: BLE001
            logger.debug("在线查询 QQ 昵称失败: {} | {}", user_id, e)
        return ""

    @staticmethod
    def _build_content(text: str) -> list[dict]:
        """把一段内容按图片链接拆分为「文本 + 图片」消息段数组。"""
        segments: list[dict] = []
        for piece in _IMG_URL_RE.split(text):
            if not piece:
                continue
            if piece.startswith(("http://", "https://")):
                segments.append({"type": "image", "data": {"file": piece}})
            else:
                segments.append({"type": "text", "data": {"text": piece}})
        return segments or [{"type": "text", "data": {"text": text}}]
