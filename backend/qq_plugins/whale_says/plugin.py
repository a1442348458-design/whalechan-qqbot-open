"""独立鲸鱼说填字表情；不依赖 petpet 插件的启用状态。"""

import asyncio
import base64
import io
from pathlib import Path

from PIL import Image

from app.modules.qqbot.core.base import CommandContext, MessageSourceContext, QQPlugin, ai_tool, get_ai_tool_context
from app.modules.qqbot.core.text_box import draw_text_box


def _font_path(data: Path) -> str:
    for path in (
        data / "MiSans-Bold.ttf",
        Path("C:/Windows/Fonts/msyhbd.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
    ):
        if path.is_file():
            return str(path)
    raise ValueError("缺少中文字体，请安装 Noto Sans CJK 后重试")


class WhaleSaysPlugin(QQPlugin):
    keyword_prefixes = ("鲸鱼说",)

    def render(self, text: str) -> bytes:
        data = Path(self.context.plugin_dir) / "data"
        with Image.open(data / "blank.png") as source:
            frame = source.convert("RGBA")
        draw_text_box(frame, text, [145, 180, 488, 238], _font_path(data), 88, "#25264f")
        output = io.BytesIO()
        frame.save(output, format="PNG")
        return output.getvalue()

    async def _send(self, ctx: MessageSourceContext, text: str) -> str:
        text = text.strip()
        if not text:
            return "请提供要填写的文字，例如：鲸鱼说你要不要听听自己在说什么"
        try:
            content = await asyncio.to_thread(self.render, text)
        except ValueError as exc:
            return str(exc)
        await ctx.reply_segments([{"type": "image", "data": {"file": "base64://" + base64.b64encode(content).decode()}}])
        return "已发送鲸鱼说表情，气泡文字：" + text

    def get_keywords(self) -> dict[str, str]:
        return {"鲸鱼说": "让鲸鱼说一句话，制作填字表情"}

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        result = await self._send(ctx, ctx.args_text)
        return None if result.startswith("已发送") else result

    @ai_tool(
        name="send_whale_says",
        description=(
            "生成并发送鲸鱼说填字表情。准备表达无语、吐槽、嘲讽或语气较强的回怼时，可优先用这张鲸鱼娘表情承载台词；"
            "用户要求‘鲸鱼说…’时也调用。text 是你想说的完整短句，建议 5～60 字，不超过 500 字；"
            "自动在气泡内换行和缩小，不需要 QQ 号或头像。发送成功后不要再重复发送同一句文字。"
        ),
    )
    async def tool_say(self, text: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        return await self._send(ctx, text)
