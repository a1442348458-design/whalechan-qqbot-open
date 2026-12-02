import asyncio
import json
from base64 import b64encode
from pathlib import Path

import httpx
from PIL import Image

from app.config.setting import settings
from app.core.logger import logger
from app.modules.message.websocket.message import MessageSegment
from app.modules.qqbot.bot.image_edit import get_image_edit_candidates
from app.modules.qqbot.bot.schema import ImageEditProfileInputSchema
from app.modules.qqbot.core.avatar import qq_avatar_url, resolve_avatar_user
from app.modules.qqbot.core.base import CommandContext, MessageSourceContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.image_input import normalize_qq_image, read_qq_image

from .editor import ImageEditError, ImageEditor

_PROMPTS: dict[str, str] = json.loads((Path(__file__).parent / "prompts" / "presets.json").read_text(encoding="utf-8"))
_PROMPTS["角色卡"] += (
    "\n\n图片文字要求：所有可见文字都使用简体中文，包括标题、栏目、标签、注释和角色设定说明。"
    "使用清晰易读的中文字体。栏目可命名为「角色设定」「正面」「侧面」「背面」「表情」「姿势」「服装设定」。"
    "把原提示词中的英文栏目名翻译成中文，避免英文占位符、拼音和乱码。"
)
_PROMPTS["像素化"] = (
    "Redraw the subject from the reference as carefully crafted 16-bit pixel art. Preserve the subject's identity, pose, "
    "silhouette, outfit, and signature colors. Build the image on a consistent pixel grid with crisp square pixels, "
    "a limited palette, and stepped shading. Keep the original composition and use coherent pixel art for the background."
)
_TOTAL_REQUEST_TIMEOUT = 300


class ImageTransformPlugin(QQPlugin):
    async def on_load(self) -> None:
        self._jobs: dict[tuple[int | None, int, str], asyncio.Task[None]] = {}
        self._workers = asyncio.Semaphore(2)

    async def on_unload(self) -> None:
        jobs = tuple(self._jobs.values())
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    @command("手办化", help="把原图变成手办展示图", usage="带图或回复图片发送 #手办化")
    async def cmd_figurine(self, ctx: CommandContext) -> str | None:
        return self._enqueue(ctx, "手办化")

    @command("cos化", help="把原图变成真人 Cosplay 照片", usage="带图或回复图片发送 #cos化")
    async def cmd_cos(self, ctx: CommandContext) -> str | None:
        return self._enqueue(ctx, "cos化")

    @ai_tool(
        name="generate_figurine",
        description="仅当当前用户明确要求将所附或所引用的单张图片变成收藏手办时调用，例如‘把这张图做成手办’。工具会在原 QQ 会话发送回执和结果，每次请求只调用一次。",
    )
    async def tool_figurine(self) -> str:
        return self._enqueue_from_agent("手办化")

    @ai_tool(
        name="generate_cosplay",
        description="仅当当前用户明确要求将所附或所引用的单张图片变成真人 Cosplay 照片时调用，例如‘让真人 Cos 一下这个角色’。工具会在原 QQ 会话发送回执和结果，每次请求只调用一次。",
    )
    async def tool_cos(self) -> str:
        return self._enqueue_from_agent("cos化")

    @command("玩偶化", help="把原图角色变成毛绒玩偶", usage="带图或回复图片发送 #玩偶化")
    async def cmd_plush(self, ctx: CommandContext) -> str | None:
        return self._enqueue(ctx, "玩偶化")

    @ai_tool(
        name="generate_plush",
        description="仅当当前用户明确要求把原图角色变成毛绒玩偶时调用，使用所附或所引用的单张图片。工具会在原 QQ 会话发送回执和结果。",
    )
    async def tool_plush(self) -> str:
        return self._enqueue_from_agent("玩偶化")

    @command("角色卡", help="把原图角色做成包含三视图、表情及服装的角色设定图", usage="带图或回复图片发送 #角色卡")
    async def cmd_character_sheet(self, ctx: CommandContext) -> str | None:
        return self._enqueue(ctx, "角色卡")

    @ai_tool(
        name="generate_character_sheet",
        description="生成包含三视图、表情及服装的中文角色设定图。用 QQ 头像制作时必须传 use_avatar=true，实际 @ 对方时 name 留空，按群昵称或群名片指定时传 name。用随消息发送或引用的图片时保持默认参数。结果发回原会话。",
    )
    async def tool_character_sheet(self, use_avatar: bool = False, name: str = "") -> str:
        if use_avatar or name.strip():
            return await self._enqueue_avatar("头像角色卡", name, _PROMPTS["角色卡"])
        return self._enqueue_from_agent("角色卡")

    @command("像素化", help="用 AI 把原图重绘成像素画", usage="带图或回复图片发送 #像素化")
    async def cmd_pixel_art(self, ctx: CommandContext) -> str | None:
        return self._enqueue(ctx, "像素化")

    @ai_tool(
        name="generate_pixel_art",
        description="仅当当前用户明确要求用 AI 把原图重绘成像素画时调用，使用所附或所引用的单张图片。工具会在原 QQ 会话发送回执和结果。",
    )
    async def tool_pixel_art(self) -> str:
        return self._enqueue_from_agent("像素化")

    @ai_tool(
        name="edit_image",
        description="用户明确要求按自定义描述修改一张随消息发送或引用的图片时调用。instructions 填用户的改图要求，例如把背景换成雪山。固定风格优先用对应工具。本工具会向原 QQ 会话发送回执和结果，每次请求调用一次。",
    )
    async def tool_edit_image(self, instructions: str) -> str:
        prompt = instructions.strip()
        if not prompt or len(prompt) > 2000:
            return "请提供 1 到 2000 字的改图要求。"
        return self._enqueue_from_agent("改图", prompt=prompt)

    @ai_tool(
        name="redraw_user_avatar",
        description="按用户的要求用指定群友的 QQ 头像作为原图重绘。实际 @ 了目标时 name 留空，按群昵称或群名片指定时填 name。"
        "instructions 填重绘要求，例如改为水彩风格。一次只处理一人；遇到重名或 @ 多人，请用户确认。进度和结果会发回原会话。",
    )
    async def tool_redraw_user_avatar(self, instructions: str, name: str = "") -> str:
        prompt = instructions.strip()
        if not prompt or len(prompt) > 2000:
            return "请提供 1 到 2000 字的头像重绘要求。"
        return await self._enqueue_avatar("头像重绘", name, prompt)

    async def _enqueue_avatar(self, style: str, name: str, prompt: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在发起请求的 QQ 会话中使用。"
        try:
            user_id = await resolve_avatar_user(ctx, name)
        except ValueError as exc:
            return str(exc)
        reference = MessageSegment("image", {"url": qq_avatar_url(user_id)})
        return self._enqueue(ctx, style, prompt=prompt, reference=reference) or f"已受理{style}任务。进度和结果会发回原 QQ 会话。"

    @ai_tool(
        name="generate_image",
        description="用户要求画图或生成图片时，按文字描述从零生成一张图。prompt 填画面要求。修改用户提供的原图应使用 edit_image。工具受理后会向原 QQ 会话发送回执和结果，请等待任务完成。",
    )
    async def tool_generate_image(self, prompt: str) -> str:
        prompt = prompt.strip()
        if not prompt or len(prompt) > 2000:
            return "请提供 1 到 2000 字的画面描述。"
        return self._enqueue_from_agent("文生图", prompt=prompt)

    def _enqueue_from_agent(self, style: str, *, prompt: str | None = None) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在发起请求的 QQ 会话中使用。"
        return self._enqueue(ctx, style, prompt=prompt) or f"已受理{style}任务。进度和结果会发送到原 QQ 会话，等待任务完成即可。"

    def _enqueue(self, ctx: MessageSourceContext, style: str, *, prompt: str | None = None, reference: MessageSegment | None = None) -> str | None:
        if getattr(settings, "MESSAGE_TRANSPORT", "onebot") == "qq_official":
            return "图片风格转换目前通过 NapCat（OneBot）接入。"

        images = []
        if reference is not None:
            images = [reference]
        elif style != "文生图":
            images = [seg for seg in ctx.message.message if seg.type == "image"]
        if len(images) > 1:
            return "请每次只带一张原图。"
        if style != "文生图" and not images and not any(seg.type == "reply" for seg in ctx.message.message):
            if style == "改图":
                return "请带一张图或引用一张图片，并说明想怎么改。"
            usage = f"请带一张图，或回复原图后发送 #{style}。"
            if style == "角色卡":
                usage += "查看跑团角色属性请发 #跑团角色卡。"
            return usage

        key = (ctx.group_id, ctx.user_id, style)
        if key in self._jobs:
            return "你的同类任务正在生成，请稍候。"
        if len(self._jobs) >= 8:
            return "生成任务较多，请稍后再试。"
        job = asyncio.create_task(self._generate(ctx, images[0] if images else None, style, prompt if prompt is not None else _PROMPTS[style]))
        self._jobs[key] = job
        job.add_done_callback(lambda _: self._jobs.pop(key, None))
        return None

    @staticmethod
    async def _source_image(ctx: MessageSourceContext, image: MessageSegment | None) -> bytes:
        if image is None:
            try:
                quoted = await ctx.read_quoted_message()
            except Exception as exc:
                raise ImageEditError("读取引用图片失败，请重新发送原图。") from exc

            segments = quoted.get("message") or quoted.get("content")
            if not isinstance(segments, list):
                raise ImageEditError("引用消息里没有可用的图片，请重新发送原图。")
            images = [seg["data"] for seg in segments if isinstance(seg, dict) and seg.get("type") == "image" and isinstance(seg.get("data"), dict)]
            if len(images) != 1:
                raise ImageEditError("请引用一条只含一张图片的消息，或直接发送原图。")
            image = MessageSegment("image", images[0])

        try:
            async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
                content = await read_qq_image(client, image)
            return await asyncio.to_thread(normalize_qq_image, content)
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError, httpx.HTTPError) as exc:
            raise ImageEditError("原图读取失败，请重新发送一张不超过 5 MB 的图片。") from exc

    @staticmethod
    async def _edit_with_failover(candidates: list[ImageEditProfileInputSchema], reference: bytes | None, style: str, prompt: str) -> bytes:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _TOTAL_REQUEST_TIMEOUT
        last_error = None
        for profile in candidates:
            timeout = min(profile.request_timeout, deadline - loop.time())
            if timeout <= 0:
                break
            try:
                editor = ImageEditor.from_profile(profile)
                async with asyncio.timeout(timeout), httpx.AsyncClient(timeout=timeout) as client:
                    return await editor.edit(client, reference, prompt)
            except (TimeoutError, httpx.TimeoutException):
                last_error = ImageEditError("图片生成超时，请稍后再试。")
            except ImageEditError as exc:
                last_error = exc
            except httpx.HTTPError:
                last_error = ImageEditError("无法连接图生图 API，请稍后再试。")
            logger.warning("图生图 API 调用失败: id={} provider={} style={}", profile.id, profile.provider, style)

        if len(candidates) == 1 and last_error is not None:
            raise last_error
        raise ImageEditError("可用的图生图 API 均调用失败，请稍后再试。")

    async def _generate(self, ctx: MessageSourceContext, image: MessageSegment | None, style: str, prompt: str) -> None:
        try:
            async with asyncio.timeout(5):
                candidates = await get_image_edit_candidates()
            if not candidates:
                raise ImageEditError("图片风格转换尚未配置图生图模型和 API Key，请联系管理员。")

            try:
                label = "" if style == "文生图" else style
                await ctx.reply(f"开始生成{label}{'' if style == '头像角色卡' else '图片'}，请稍候。")
            except Exception as exc:
                logger.warning("图片生成回执发送失败: style={} error={}", style, type(exc).__name__)
                return

            async with self._workers:
                async with asyncio.timeout(30):
                    try:
                        reference = None if style == "文生图" else await self._source_image(ctx, image)
                    except ImageEditError as exc:
                        if style in {"头像重绘", "头像角色卡"}:
                            raise ImageEditError("QQ 头像读取失败，请稍后重试。") from exc
                        raise
                output = await self._edit_with_failover(candidates, reference, style, prompt)
                encoded = b64encode(output).decode("ascii")
        except ImageEditError as exc:
            result = str(exc)
        except (TimeoutError, httpx.TimeoutException):
            result = "图片生成超时，请稍后再试。"
        except Exception as exc:
            logger.warning("图片生成失败: style={} error={}", style, type(exc).__name__)
            result = "图片生成失败，请稍后再试。"
        else:
            result = None

        try:
            if result:
                await ctx.reply(result)
            else:
                await ctx.reply_segments([{"type": "image", "data": {"file": f"base64://{encoded}"}}], quote=True)
                logger.info("图片生成结果已发送: style={}", style)
        except Exception as exc:
            logger.warning("图片生成结果发送失败: style={} error={}", style, type(exc).__name__)
