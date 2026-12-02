"""Eridanus 风格的 JM 群聊指令与每日订阅。"""

import asyncio
import base64
import json
import random
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from jmcomic.jm_exception import MissingAlbumPhotoException

from app.common.enums import RET
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import AiToolContext, CommandContext, MessageSourceContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.help_image import render_help_image
from app.modules.qqbot.core.pdf import PDF_PASSWORD, pdf_filename

from .media import ChapterOutOfRange, download_pdf, illustrated_results, preview_pdf, ranking, results_pdf

_TIMEZONE = ZoneInfo("Asia/Shanghai")
_PUSH_TIME = (16, 58)
_REQUEST_TIMEOUT = 600.0
_RANDOM_PREVIEW_ATTEMPTS = 5
_TODAY_TITLE = "今日 JM 热门榜"
_WEEK_TITLE = "本周 JM 热门榜"
_BLOCKED_ALBUMS = {"350234", "350235"}
_SEARCH = re.compile(r"^(?:jm|JM)搜[:： ]?(.*)$")
_ALBUM_COMMAND = re.compile(r"^(?:jm验车|验车|jm下载)(.*)$", re.IGNORECASE)
_RANKINGS = {"今日jm": "today", "今日JM": "today", "本周jm": "week", "本周JM": "week"}


@lru_cache(maxsize=1)
def _help_image() -> bytes:
    return render_help_image(
        [
            ("搜索与排行", "", [
                ("jm搜 关键词", "搜索作品"),
                ("今日jm", "查看今日热门榜"),
                ("本周jm", "查看本周热门榜"),
            ]),
            ("试读与下载", f"所有 JM PDF 的打开密码为 {PDF_PASSWORD}。", [
                ("验车 作品ID", "预览前 6 页，也可用 #jm验车"),
                ("随机本子", "从本月热门榜随机选一本"),
                ("jm下载 作品ID [章节号]", "默认只下载第一章 PDF"),
            ]),
            ("每日榜订阅", "每天北京时间 16:58 推送今日榜。", [
                ("cron add jm每日推送", "订阅本群推送"),
                ("cron remove jm每日推送", "取消本群订阅"),
                ("测试定时任务", "机器人主人手动推送"),
            ]),
        ],
        title="JM 漫画 · 专用帮助",
        subtitle="在 QQ 群聊中使用以下命令",
        footer="WhaleChan · 发送 JM帮助 或问 Agent「JM 怎么用」",
    )


def _parse(text: str) -> tuple[str, str] | None:
    if match := _SEARCH.fullmatch(text):
        return "search", match[1].strip()
    if text in _RANKINGS:
        return "ranking", _RANKINGS[text]
    if match := _ALBUM_COMMAND.fullmatch(text):
        return ("download" if text.lower().startswith("jm下载") else "preview"), match[1].strip()
    return {
        "随机本子": ("random", ""),
        "/cron add jm每日推送": ("subscribe", ""),
        "/cron remove jm每日推送": ("unsubscribe", ""),
        "测试定时任务": ("test_schedule", ""),
    }.get(text)


def _base64_file(content: bytes) -> str:
    return "base64://" + base64.b64encode(content).decode("ascii")


class JMComicPlugin(QQPlugin):
    async def on_load(self) -> None:
        self._state_file = self.context.plugin_dir.parents[1] / "data" / "jmcomic" / "subscriptions.json"
        self._subscriptions = self._load_subscriptions(self._state_file)
        self._tasks: set[asyncio.Task] = set()
        self._running: set[tuple] = set()
        self._workers = asyncio.Semaphore(2)
        self._scheduler = asyncio.create_task(self._schedule())

    async def on_unload(self) -> None:
        tasks = [self._scheduler, *self._tasks]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    def _load_subscriptions(path: Path) -> dict[str, dict[str, int]]:
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    async def on_message(self, ctx: MessageSourceContext) -> None:
        if not ctx.is_group or not ctx.group_id:
            return
        parsed = _parse((ctx.message.plain_text or "").strip())
        if parsed is None or parsed[0] == "random":
            return
        await self._enqueue(ctx, *parsed)

    def get_keywords(self) -> dict[str, str]:
        return {"随机本子": "随机预览一部 JM 漫画", "JM帮助": "查看 JM 专用帮助"}

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        if ctx.command == "JM帮助":
            return await self.cmd_help(ctx)
        return await self.cmd_random_preview(ctx)

    @command("JM帮助", help="查看 JM 专用帮助", usage="#JM帮助")
    async def cmd_help(self, ctx: CommandContext) -> str | None:
        if ctx.args_text:
            return "用法：JM帮助 或 #JM帮助"
        await self._send_help(ctx)
        return None

    @ai_tool(description="直接发送 JM 专用帮助图片到当前 QQ 会话。用户询问 JM 帮助、JM 有哪些命令或 JM 怎么用时调用。")
    async def jm_help(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在 QQ 会话中使用 JM帮助。"
        await self._send_help(ctx)
        return "已发送 JM 专用帮助图片。"

    async def _send_help(self, ctx: MessageSourceContext) -> None:
        png = await asyncio.to_thread(_help_image)
        await ctx.reply_segments([{"type": "image", "data": {"file": _base64_file(png)}}])
        self._media_sent(ctx)

    async def _send_pdf(self, ctx: MessageSourceContext, pdf: bytes) -> None:
        file = await asyncio.to_thread(_base64_file, pdf)
        await ctx.host.upload_group_file(ctx.group_id, file, pdf_filename())
        self._media_sent(ctx)

    @command("随机本子", help="随机预览一部 JM 漫画", usage="#随机本子")
    async def cmd_random_preview(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#随机本子")

    @command("jm搜", help="按关键词搜索 JM 漫画", usage="#jm搜 关键词")
    async def cmd_search(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#jm搜 关键词")

    @command("今日jm", help="查看 JM 今日热门榜", usage="#今日jm")
    async def cmd_today(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#今日jm")

    @command("本周jm", help="查看 JM 本周热门榜", usage="#本周jm")
    async def cmd_week(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#本周jm")

    @command("验车", help="预览指定 JM 漫画", usage="#验车 作品ID")
    async def cmd_preview(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#验车 作品ID")

    @command("jm验车", help="预览指定 JM 漫画", usage="#jm验车 作品ID")
    async def cmd_jm_preview(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#jm验车 作品ID")

    @command("jm下载", help="下载指定章节的 JM PDF，默认第一章", usage="#jm下载 作品ID [章节号]")
    async def cmd_download(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#jm下载 作品ID [章节号]")

    @command("cron", help="订阅或取消 JM 每日榜", usage="#cron add/remove jm每日推送")
    async def cmd_subscription(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#cron add jm每日推送 或 #cron remove jm每日推送")

    @command("测试定时任务", help="手动触发 JM 今日榜推送", usage="#测试定时任务")
    async def cmd_test_schedule(self, ctx: CommandContext) -> str | None:
        return await self._run_prefixed(ctx, "#测试定时任务")

    async def _run_prefixed(self, ctx: CommandContext, usage: str) -> str | None:
        if not ctx.is_group or not ctx.group_id:
            return "请在 QQ 群聊中使用 JM 命令。"
        text = " ".join(("/cron", *ctx.args)) if ctx.command == "cron" else f"{ctx.command} {ctx.args_text}".strip()
        parsed = _parse(text)
        if parsed is None:
            return f"用法：{usage}"
        await self._enqueue(ctx, *parsed)
        return None

    async def _enqueue(self, ctx: MessageSourceContext, action: str, value: str) -> None:
        key = (ctx.group_id, ctx.user_id, action, value)
        if error := self._reserve(key):
            await ctx.reply(error)
            return
        task = asyncio.create_task(self._handle(ctx, key, action, value))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _reserve(self, key: tuple) -> str:
        if key in self._running:
            return "相同任务正在处理，请稍候。"
        if max(len(self._running), len(self._tasks)) >= 12:
            return "JM 任务较多，请稍后再试。"
        self._running.add(key)
        return ""

    async def _invoke(self, action: str, value: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None or not ctx.is_group or not ctx.group_id:
            return "JM 工具仅在 QQ 群聊中可用。"
        key = (ctx.group_id, ctx.user_id, action, value)
        return self._reserve(key) or await self._handle(ctx, key, action, value)

    @ai_tool(description=f"按关键词搜索 JM 漫画，将带作品 ID 的结果以 PDF 发送到当前群，打开密码为 {PDF_PASSWORD}。")
    async def jm_search(self, keyword: str) -> str:
        return await self._invoke("search", keyword.strip())

    @ai_tool(description=f"查看 JM 今日或本周热门榜，并将榜单以 PDF 发送到当前群，打开密码为 {PDF_PASSWORD}。")
    async def jm_ranking(self, period: Literal["today", "week"]) -> str:
        return await self._invoke("ranking", period)

    @ai_tool(description=f"按数字作品 ID 验车，向当前群发送第一章的试读 PDF，打开密码为 {PDF_PASSWORD}。")
    async def jm_preview(self, album_id: str) -> str:
        return await self._invoke("preview", album_id.strip())

    @ai_tool(description=f"从 JM 本月热门榜随机选择一部作品，向当前群发送试读 PDF，打开密码为 {PDF_PASSWORD}。")
    async def jm_random_preview(self) -> str:
        return await self._invoke("random")

    @ai_tool(description=f"下载指定 JM 作品的一章，PDF 打开密码为 {PDF_PASSWORD}。chapter 从 1 开始，省略时下载第一章。")
    async def jm_download(self, album_id: str, chapter: int | None = None) -> str:
        if not re.fullmatch(r"[0-9]{1,12}", album_id.strip()):
            return "请输入数字作品 ID。"
        args = album_id.strip() if chapter is None else f"{album_id.strip()} {chapter}"
        return await self._invoke("download", args)

    @ai_tool(description="用户明确要求时，订阅或取消当前群每天 16:58 的 JM 今日榜。subscribe 为 true 时订阅。")
    async def jm_daily_subscription(self, subscribe: bool) -> str:
        return await self._invoke("subscribe" if subscribe else "unsubscribe")

    @staticmethod
    async def _reply(ctx: MessageSourceContext, text: str) -> str:
        if not isinstance(ctx, AiToolContext):
            await ctx.reply(text)
        return text

    @staticmethod
    def _media_sent(ctx: MessageSourceContext) -> None:
        if isinstance(ctx, AiToolContext):
            ctx.sent_media = True

    @staticmethod
    async def _notify_complete(ctx: MessageSourceContext, text: str) -> None:
        try:
            await ctx.reply_segments([
                {"type": "at", "data": {"qq": str(ctx.user_id)}},
                {"type": "text", "data": {"text": f" {text}"}},
            ])
        except Exception:
            logger.exception("JM 完成提醒发送失败")

    async def _handle(self, ctx: MessageSourceContext, key: tuple, action: str, value: str) -> str:
        try:
            async with asyncio.timeout(_REQUEST_TIMEOUT):
                return await self._execute(ctx, key, action, value)
        except TimeoutError:
            logger.warning("JM 任务超过处理期限: {}", action)
            text = "JM 请求处理超时。若群里还没收到结果，可以重新请求。"
            await self._notify_complete(ctx, text)
            return text

    async def _execute(self, ctx: MessageSourceContext, key: tuple, action: str, value: str) -> str:
        completion = ""
        try:
            if action in {"subscribe", "unsubscribe"}:
                return await self._update_subscription(ctx, subscribe=action == "subscribe")
            if action == "test_schedule":
                config = await ctx.host.get_ai_runtime_config() or {}
                if str(config.get("owner_qq")) == str(ctx.user_id):
                    await self._push_rankings()
                return ""
            if action == "search" and not value:
                return await self._reply(ctx, "用法：jm搜 关键词")
            if action == "download":
                selection = re.fullmatch(r"([0-9]{1,12})(?:\s+([0-9]{1,9}))?", value)
                if selection is None or selection[2] is not None and int(selection[2]) < 1:
                    return await self._reply(ctx, "用法：#jm下载 作品ID [章节号]，例如 #jm下载 123456 2。")
                value, chapter = selection[1], int(selection[2] or 1)
            elif action == "preview" and not re.fullmatch(r"[0-9]{1,12}", value):
                return await self._reply(ctx, "请输入数字车牌号，例如：验车 123456。")
            if action in {"preview", "download"}:
                value = str(int(value))
                if value in _BLOCKED_ALBUMS:
                    return await self._reply(ctx, "该车牌号暂不提供预览或下载。")

            await ctx.reply("正在处理 JM 请求，下载和发送可能需要一些时间。完成后会 @你。")
            async with self._workers:
                if action in {"search", "ranking"}:
                    period = value if action == "ranking" else ""
                    keyword = value if action == "search" else ""
                    matches = await asyncio.to_thread(illustrated_results, period, keyword)
                    if not matches:
                        return await self._reply(ctx, "没有找到相关作品。")
                    label = "JM 搜索结果" if keyword else (_TODAY_TITLE if period == "today" else _WEEK_TITLE)
                    title = f"「{keyword}」的搜索结果" if keyword else label
                    pdf = await asyncio.to_thread(results_pdf, title, matches)
                    await self._send_pdf(ctx, pdf)
                    completion = f"已上传{label} PDF，共 {len(matches)} 条。"
                    return completion
                elif action == "download":
                    pdf, chapter_count = await asyncio.to_thread(download_pdf, value, chapter)
                    summary = f"已上传第 {chapter} 章 PDF（共 {chapter_count} 章）。"
                    if chapter_count > 1:
                        other_chapter = 2 if chapter == 1 else 1
                        summary += f"下载其他章节可发 #jm下载 {value} {other_chapter}。"
                    await self._send_pdf(ctx, pdf)
                    completion = summary
                    return completion
                else:
                    if action == "random":
                        monthly = await asyncio.to_thread(ranking, "month", 50)
                        eligible = list(dict.fromkeys(str(album_id) for album_id, _ in monthly))
                        eligible = [album_id for album_id in eligible if album_id not in _BLOCKED_ALBUMS]
                        if not eligible:
                            return await self._reply(ctx, "本月热门榜暂无可预览的作品。")
                        for value in random.sample(eligible, min(len(eligible), _RANDOM_PREVIEW_ATTEMPTS)):
                            try:
                                pdf, page_count = await asyncio.to_thread(preview_pdf, value)
                            except MissingAlbumPhotoException:
                                continue
                            if page_count:
                                break
                        else:
                            return await self._reply(ctx, "本次抽到的作品暂时都无法生成试读，请再试一次。")
                    else:
                        pdf, page_count = await asyncio.to_thread(preview_pdf, value)
                        if not page_count:
                            return await self._reply(ctx, "这部作品没有可预览的页面。")
                    await self._send_pdf(ctx, pdf)
                    completion = f"已上传 JM{value} 试读 PDF，共 {page_count} 页。"
                    return completion
        except ChapterOutOfRange as exc:
            if not exc.chapter_count:
                return await self._reply(ctx, "这部作品没有可下载的章节。")
            return await self._reply(ctx, f"这部作品只有 {exc.chapter_count} 章，请输入 1 到 {exc.chapter_count} 之间的章节号。")
        except CustomException as exc:
            if exc.code == RET.TIMEOUT.code:
                return await self._reply(ctx, "QQ 没有及时确认发送，请先查看群里是否已收到结果，再决定是否重试。")
            logger.exception("JM 指令执行失败: {}", action)
            return await self._reply(ctx, "JM 请求失败，请稍后再试。")
        except Exception:
            logger.exception("JM 指令执行失败: {}", action)
            return await self._reply(ctx, "JM 请求失败，请稍后再试。")
        finally:
            self._running.discard(key)
            if completion:
                await self._notify_complete(ctx, completion)

    async def _update_subscription(self, ctx: MessageSourceContext, *, subscribe: bool) -> str:
        group = str(ctx.group_id)
        current = self._subscriptions.get(group)
        if subscribe == bool(current):
            return await self._reply(ctx, "本群已经订阅 JM 每日推送。" if subscribe else "本群尚未订阅 JM 每日推送。")
        subscriptions = dict(self._subscriptions)
        if subscribe:
            subscriptions[group] = {"user_id": ctx.user_id}
        else:
            subscriptions.pop(group)
        self._state_file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._state_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(subscriptions), encoding="utf-8")
        temporary.replace(self._state_file)
        self._subscriptions = subscriptions
        return await self._reply(ctx, "已订阅 JM 每日推送，每天 16:58 发送今日榜。" if subscribe else "已取消 JM 每日推送。")

    async def _schedule(self) -> None:
        last_push = None
        while True:
            now = datetime.now(_TIMEZONE)
            if (now.hour, now.minute) == _PUSH_TIME and now.date() != last_push:
                last_push = now.date()
                await self._push_rankings()
            await asyncio.sleep(15)

    async def _push_rankings(self) -> None:
        if not self._subscriptions:
            return
        access = AccessService.instance()
        try:
            group_list = await self.context.host.get_group_list()
            joined = {str(group["group_id"]) for group in group_list}
            targets = [
                (group_id, subscription)
                for group_id, subscription in self._subscriptions.items()
                if group_id in joined
                and not access.is_globally_blocked(group_id=int(group_id), user_id=subscription["user_id"])
                and access.check_plugin_allowed(self.meta.name, group_id=int(group_id), user_id=subscription["user_id"])
            ]
            if not targets:
                return
            async with self._workers:
                matches = await asyncio.to_thread(illustrated_results, "today")
                if not matches:
                    return
                pdf = await asyncio.to_thread(results_pdf, _TODAY_TITLE, matches)
                file = await asyncio.to_thread(_base64_file, pdf)
            for group_id, subscription in targets:
                if self._subscriptions.get(group_id) != subscription:
                    continue
                try:
                    await self.context.host.upload_group_file(int(group_id), file, pdf_filename())
                except Exception:
                    logger.exception("JM 每日榜单推送失败: {}", group_id)
        except Exception:
            logger.exception("JM 每日榜单任务失败")
