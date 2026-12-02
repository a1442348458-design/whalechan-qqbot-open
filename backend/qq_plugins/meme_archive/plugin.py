import asyncio
import re
from base64 import b64encode

from app.modules.qqbot.core.base import AiToolContext, CommandContext, MessageSourceContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.meme_archive.service import read_random_image

_REQUEST = re.compile(
    r"(?:(?:请|麻烦|能不能|可以)?(?:给我|帮我)?(?:随机)?"
    r"(?:发(?:给我|我)?|来|给我?|我想看|我想要|我要)?(?:一)?(?:张|个)?)吊图(?:吧|呗|吗|嘛|谢谢)?"
)


class MemeArchivePlugin(QQPlugin):
    accepts_private = True
    accepts_at_mention = True

    @staticmethod
    async def _send_random(ctx: MessageSourceContext) -> str | None:
        content = await asyncio.to_thread(read_random_image)
        if content is None:
            return "吊图库现在是空的，等有图了再来抽吧。"
        encoded = b64encode(content).decode("ascii")
        await ctx.reply_segments([{"type": "image", "data": {"file": f"base64://{encoded}"}}])
        return None

    @command("吊图", help="随机发一张吊图", usage="#吊图")
    async def cmd_meme(self, ctx: CommandContext) -> str | None:
        return await self._send_random(ctx)

    async def on_fallback(self, ctx: AiToolContext) -> bool:
        if ctx.is_group and not any(segment.type == "at" and str(segment.data.get("qq")) == str(ctx.message.self_id) for segment in ctx.message.message):
            return False
        text = "".join(ctx.message.plain_text.split()).rstrip("。！？!?~～")
        if not _REQUEST.fullmatch(text):
            return False
        if message := await self._send_random(ctx):
            await ctx.reply(message)
        return True

    @ai_tool(
        name="send_random_meme",
        description="仅当用户明确要求发吊图时调用。从吊图库随机选择一张原图并直接发到当前 QQ 会话。每次请求调用一次。",
    )
    async def tool_send_random_meme(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在 QQ 会话中索取吊图。"
        return await self._send_random(ctx) or "已发送一张随机吊图。"
