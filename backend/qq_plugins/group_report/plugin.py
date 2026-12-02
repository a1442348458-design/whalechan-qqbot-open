"""群聊日报插件：记录群消息并生成「日报 / 周报」卡片图。

- 数据源：优先 NapCat 「get_group_msg_history」历史接口（**可回溯**，含启用插件之前的消息，
  自动向前翻页补齐窗口）；接口不可用或窗口内无数据时，退回本地记录兜底（``on_message`` 持续落库）；
- 生成：``#日报`` / ``#周报`` 命令 + ``group_report`` AI 工具 + 「定时订阅」自动推送；
- 交互：触发成功先回执「开始生成」（防用户重复发送）；同一群、同类报表 ``RESULT_CACHE_TTL``
  秒内重复触发**直接复用上一次结果**（节流）；订阅等程序化调用（虚拟消息）不回执；
- 内容：活跃榜 Top5 + 趣味头衔 + 热词云 + 时段分布 + AI 点评（复用机器人 AI 配置，失败自动跳过）；
- 本地记录：``app/modules/qqbot/group_report``（``qqbot_group_message`` 表），默认保留 30 天自动清理；
- 开关：插件「启用」开关 + 黑/白名单自由控制生效的群（白名单模式可只统计指定群）。
"""

import asyncio
import base64
import logging
import random
from collections import Counter
from contextlib import suppress
from datetime import datetime, time, timedelta
from io import BytesIO
from pathlib import Path
from time import monotonic
from typing import Any

import jieba
from langchain_core.messages import HumanMessage, SystemMessage
from loguru import logger
from PIL import Image, ImageDraw, ImageFont
from wordcloud import WordCloud

from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import CommandContext, MessageSourceContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.whale_theme import (
    BODY,
    CYAN,
    INK,
    LINE,
    MIST,
    MUTED,
    PAGE_BG,
    PRIMARY,
    SKY,
    WHITE,
    WORD_COLORS,
    load_whale_girl,
    ocean_header,
)
from app.modules.qqbot.group_report.service import GroupReportService, utc_to_local
from app.utils.chat_models import build_chat_model

# 消息保留天数（超期自动清理）
RETENTION_DAYS = 30
# AI 点评开关（日/周报均默认开启；调用失败/超时自动降级为无点评）
AI_COMMENT_ENABLED = True
# 头衔授予的最低发言门槛（防「3 条消息拿称号」）
TITLE_MIN_MESSAGES = 10
# 活跃榜展示人数
TOP_N = 5
# 结果节流：同一群、同类报表在 N 秒内重复触发时，直接复用上一次生成的结果（避免重复生成 / 刷屏）
RESULT_CACHE_TTL = 300
# 拉取历史消息的每页条数 / 最大翻页数（防御超大群拉爆调用数与内存）
HISTORY_PAGE_SIZE = 1000
HISTORY_MAX_PAGES = 10
# 过期数据清理间隔（秒）
CLEANUP_INTERVAL = 6 * 3600

# 卡片配色见 `app/modules/qqbot/core/whale_theme.py`（鲸鱼娘主题，与帮助图共用）

# 词云停用词（虚词/语气词/网络填充词，避免词云全是噪声）
_STOPWORDS = {
    "的", "了", "是", "在", "我", "你", "他", "她", "它", "们", "这", "那", "就", "都", "也", "还", "又", "和",
    "与", "及", "或", "被", "把", "给", "让", "对", "从", "到", "有", "没", "没有", "不", "不是", "就是", "还是",
    "什么", "怎么", "为什么", "哪个", "哪", "多少", "这样", "那样", "这个", "那个", "这些", "那些", "一个",
    "一下", "一点", "可以", "应该", "需要", "觉得", "知道", "感觉", "现在", "今天", "明天", "昨天", "时候",
    "已经", "自己", "我们", "你们", "他们", "大家", "这里", "那里", "真的", "其实", "然后", "但是", "所以",
    "因为", "如果", "虽然", "而且", "可能", "确实", "非常", "特别", "有点", "稍微", "比较", "太", "很",
    "挺", "超", "好", "好的", "嗯", "哦", "啊", "吧", "吗", "呢", "呀", "哇", "嘿", "诶", "哎", "唉", "喂",
    "哈哈", "哈哈哈", "哈哈哈哈", "嘿嘿", "嘻嘻", "呵呵", "emmm", "emm", "hhh", "hhhh", "233", "2333", "666",
    "6666", "或者", "不过", "只是", "不能", "不会", "不要", "别", "不用", "不如", "一样", "一直", "一开始",
}
# 纯笑声/拟声叠字（如「啊啊啊」「呜呜呜」）
_SOUND_CHARS = set("哈嘿嘻呵呜嗷嘤啦嗯啊呃")
# 纯标点判定集
_PUNCT_CHARS = set("，。！？、~～….,!?;:：；'\"“”‘’()（）[]【】<>《》-=+*/\\|@#￥$%^&_ \t")


def _tokenize(text: str) -> list[str]:
    """jieba 分词 + 噪声过滤（单字/停用词/纯数字/链接/@/纯标点/笑声）"""
    words: list[str] = []
    for raw in jieba.cut(text):
        word = raw.strip()
        if len(word) < 2 or word in _STOPWORDS:
            continue
        if word.isdigit():
            continue
        if "@" in word or "http" in word.lower() or "www." in word.lower():
            continue
        if all(ch in _PUNCT_CHARS for ch in word):
            continue
        if all(ch in _SOUND_CHARS for ch in word):
            continue
        words.append(word)
    return words


class GroupReportPlugin(QQPlugin):
    """群聊日报插件"""

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._cleanup_task: asyncio.Task | None = None
        self._jieba_ready = False
        self._font_paths: dict[bool, str | None] = {}
        self._fonts: dict[tuple[bool, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}
        self._report_cache: dict[str, tuple[float, bytes]] = {}  # "群:天数" -> (生成时刻, 图片字节)，节流复用
        self._generating: set[str] = set()  # 正在生成的 "群:天数"（防重复触发）

    # ── 生命周期 ──

    async def on_load(self) -> None:
        self._cleanup_task = asyncio.create_task(self._cleanup_loop())
        logger.info("群聊日报插件已加载（消息记录已开启，数据保留 {} 天）", RETENTION_DAYS)

    async def on_unload(self) -> None:
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None

    async def _cleanup_loop(self) -> None:
        """周期清理过期消息（启动先清理一次，之后每 6 小时一次）"""
        while True:
            try:
                await GroupReportService.instance().cleanup(RETENTION_DAYS)
            except Exception as e:  # noqa: BLE001
                logger.warning("群日报过期数据清理失败: {}", e)
            await asyncio.sleep(CLEANUP_INTERVAL)

    # ── 消息观察（记录落库，只读不接管） ──

    async def on_message(self, ctx: MessageSourceContext) -> None:
        """把每条群消息落库，作为报告数据的兜底来源（历史接口不可用时启用；异常由框架隔离）"""
        if not ctx.is_group or ctx.group_id is None:
            return
        text = (getattr(ctx.message, "plain_text", "") or "").strip()
        if text.startswith("#"):
            return  # 命令消息不计入统计
        images = 0
        ats = 0
        for seg in getattr(ctx.message, "message", None) or []:
            seg_type = getattr(seg, "type", "")
            if seg_type in ("image", "mface", "face"):
                images += 1
            elif seg_type == "at":
                ats += 1
        if not text and not images and not ats:
            return  # 无有效内容（纯语音/视频/文件等）不记录
        await GroupReportService.instance().record_message(
            group_id=ctx.group_id,
            group_name=ctx.group_name,
            user_id=ctx.user_id,
            nickname=ctx.sender_nickname,
            text=text,
            images=images,
            ats=ats,
        )

    # ── 命令触发 ──

    @command("日报", help="生成今日群聊日报", usage="#日报 [群号]")
    async def cmd_daily(self, ctx: CommandContext) -> str | None:
        return await self._command_report(ctx, days=1)

    @command("周报", help="生成最近 7 天群聊周报", usage="#周报 [群号]")
    async def cmd_weekly(self, ctx: CommandContext) -> str | None:
        return await self._command_report(ctx, days=7)

    async def _command_report(self, ctx: CommandContext, *, days: int) -> str | None:
        target = 0
        if not ctx.is_group:
            value = ctx.args_text.strip()
            if not value.isascii() or not value.isdigit() or len(value) > 19 or not 0 < int(value) < 2**63:
                return "私聊请指定你所在的群号，例如 #日报 123456 或 #周报 123456"
            target = int(value)
        return await self._build_and_send(ctx, days=days, group_id=target)

    # ── AI 工具 ──

    @ai_tool(
        name="group_report",
        description=(
            "生成并发送当前群的聊天日报/周报图片（活跃榜、趣味头衔、热词云、时段分布、点评）。"
            "当用户想总结群聊、查看群活跃度、问「今天/这周谁最活跃、群里聊了什么」时调用。"
            "私聊中必须提供 group_id 群号，且用户必须是该群成员；群聊默认当前群。"
            "参数 period：'day' 生成今日日报（默认），'week' 生成最近 7 天周报。"
        ),
    )
    async def tool_group_report(self, period: str = "day", group_id: int = 0) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        days = 7 if str(period).strip().lower() in ("week", "weekly", "周", "周报", "7") else 1
        result = await self._build_and_send(ctx, days=days, group_id=group_id)
        return result or "已发送群报表图片（节流期内复用上一次结果）"

    # ── 生成主流程 ──

    async def _build_and_send(self, ctx: MessageSourceContext, *, days: int, group_id: int = 0) -> str | None:
        label = "本周周报" if days >= 7 else "今日日报"
        if ctx.is_group:
            group_id = ctx.group_id
        else:
            if not 0 < group_id < 2**63:
                return "私聊请提供你所在的群号，例如 #日报 123456 或 #周报 123456"
            access = AccessService.instance()
            if access.is_globally_blocked(group_id=group_id, user_id=ctx.user_id) or not access.check_plugin_allowed(
                self.meta.name, group_id=group_id, user_id=ctx.user_id
            ):
                return "该群或用户不允许生成群报表"
            # 在读历史和复用缓存前校验成员身份，避免从私聊读取无权访问的群消息。
            try:
                groups = await ctx.host.get_group_list()
                joined = any(int(group["group_id"]) == group_id for group in groups)
                member = await ctx.group_member_nickname(group_id, ctx.user_id) if joined else ""
            except Exception:  # noqa: BLE001
                return "暂时无法验证群成员身份，请稍后重试或在群内生成报表"
            if not member:
                return "请确认机器人已加入该群，且你是该群成员；未生成报表"
        if group_id is None:
            return "无法确定目标群聊"
        key = f"{group_id}:{days}"
        automatic = int(getattr(ctx.message, "message_id", 0) or 0) == 0
        messages = None
        if automatic:
            messages = await self._collect_window(ctx, group_id, days=days)
            minimum = 50 if days >= 7 else 20
            if len(messages) <= minimum:
                logger.info("跳过自动群报表: group={} days={} count={}（需超过 {} 条）", group_id, days, len(messages), minimum)
                return ""

        # ① 节流：TTL 内重复触发直接复用上一次结果（不再重新生成）
        cached = self._report_cache.get(key)
        if cached is not None:
            created_at, image_bytes = cached
            elapsed = monotonic() - created_at
            if elapsed < RESULT_CACHE_TTL:
                when = "刚刚" if elapsed < 90 else f"{int(elapsed // 60)} 分钟前"
                b64 = base64.b64encode(image_bytes).decode()
                await ctx.reply_segments(
                    [
                        {"type": "text", "data": {"text": f"⏳ {when}已生成过这份{label}，直接复用上一次的结果~"}},
                        {"type": "image", "data": {"file": f"base64://{b64}"}},
                    ]
                )
                return None

        # ② 已在生成中：忽略重复请求（防御并发触发场景）
        if key in self._generating:
            return f"⏳ {label}正在生成中，稍等片刻，不用重复发送~"

        # ③ 全新生成：先回执，避免用户误以为未触发而重复发送；订阅等程序化调用（虚拟消息）不回执
        if int(getattr(ctx.message, "message_id", 0) or 0) != 0:
            await ctx.reply(f"🐋 收到，{label}开始生成啦，完成后会自动发出~")
        self._generating.add(key)
        try:
            if messages is None:
                messages = await self._collect_window(ctx, group_id, days=days)
            if not messages:
                # 无数据时不生成报告：定时订阅等程序化推送（虚拟消息）直接静默跳过、不发任何消息；
                # 用户手动触发才回一句提示（否则用户会以为命令没生效）。
                if int(getattr(ctx.message, "message_id", 0) or 0) == 0:
                    return ""
                return f"最近 {days} 天还没有可统计的消息"
            stats = self._aggregate(messages, days=days)
            freq = await asyncio.to_thread(self._word_freq, stats["texts"])
            stats["hot_words"] = [word for word, _ in freq.most_common(10)]
            comment = await self._ai_comment(ctx, stats, label) if AI_COMMENT_ENABLED else ""
            image_bytes = await asyncio.to_thread(self._render, stats, label, comment, freq)
            # 写入节流缓存（顺手清掉过期条目，避免图片长驻内存堆积）
            now = monotonic()
            expired = [k for k, (ts, _) in self._report_cache.items() if now - ts >= RESULT_CACHE_TTL]
            for expired_key in expired:
                self._report_cache.pop(expired_key, None)
            self._report_cache[key] = (now, image_bytes)
            b64 = base64.b64encode(image_bytes).decode()
            await ctx.reply_segments([{"type": "image", "data": {"file": f"base64://{b64}"}}])
            return f"📊 {label}已生成：{stats['total']} 条消息 · {stats['users']} 人参与"
        finally:
            self._generating.discard(key)

    # ── 数据获取：NapCat 历史接口（可回溯）+ 本地记录兜底 ──

    async def _collect_window(self, ctx: MessageSourceContext, group_id: int, *, days: int) -> list[dict[str, Any]]:
        """获取统计窗口内的消息（统一结构）。

        优先走 NapCat 的 ``get_group_msg_history``（可回溯到插件启用之前，自动向前翻页
        补齐窗口）；接口不可用或窗口内无数据时，退回本地记录（插件启用后持续记录）。
        """
        now_local = datetime.now()
        start_local = datetime.combine((now_local - timedelta(days=days - 1)).date(), time.min)
        start_ts = int(start_local.timestamp())
        end_ts = int((now_local + timedelta(minutes=1)).timestamp())
        try:
            raw_items = await self._fetch_history_window(ctx, group_id, start_ts=start_ts)
            messages: list[dict[str, Any]] = []
            for item in raw_items:
                normalized = self._normalize_history_item(item)
                if normalized and start_ts <= normalized["ts"] <= end_ts:
                    messages.append(normalized)
            if messages:
                # 跨页收集顺序为「页块从新到旧」，统一按时间升序（复读检测 / 早起鸟等依赖全局时序）
                messages.sort(key=lambda item: item["ts"])
                logger.debug("群日报数据源: NapCat 历史接口（{} 条）", len(messages))
                return messages
        except Exception as e:  # noqa: BLE001
            logger.warning("群日报：NapCat 历史接口不可用（{}），改用本地记录兜底", e)
        rows = await GroupReportService.instance().list_messages(group_id, days=days)
        normalized_rows = [self._normalize_db_row(row) for row in rows]
        normalized_rows.sort(key=lambda item: item["ts"])
        logger.debug("群日报数据源: 本地记录（{} 条）", len(normalized_rows))
        return normalized_rows

    async def _fetch_history_window(self, ctx: MessageSourceContext, group_id: int, *, start_ts: int) -> list[dict[str, Any]]:
        """从最新往更早翻页，收集历史接口中与窗口有交集的消息（按 message_id 去重）。

        翻页配方（NapCat v4.18+ 实测）：以当前最早一条的 ``message_seq`` 为锚点并带
        ``reverse_order=True`` 才能取到更早的消息（不带则原地返回最新窗口）；
        每页结果包含锚点消息本身，靠 message_id 去重。
        """
        collected: dict[Any, dict[str, Any]] = {}
        pages = 0
        previous_oldest_ts: int | None = None
        batch = await ctx.host.fetch_group_msg_history(group_id, count=HISTORY_PAGE_SIZE)
        while batch:
            pages += 1
            for item in batch:
                key = item.get("message_id")
                if key is not None:
                    collected[key] = item
            oldest = min(batch, key=lambda x: x.get("time") or 0)
            oldest_ts = int(oldest.get("time") or 0)
            if oldest_ts <= start_ts:
                break  # 已覆盖窗口起点
            if previous_oldest_ts is not None and oldest_ts >= previous_oldest_ts:
                break  # 翻页未前进（防御性终止，避免死循环）
            if pages >= HISTORY_MAX_PAGES:
                logger.warning("群日报：历史消息超过 {} 页上限，仅统计最近部分消息", HISTORY_MAX_PAGES)
                break
            seq = oldest.get("message_seq")
            if seq is None:
                break
            previous_oldest_ts = oldest_ts
            batch = await ctx.host.fetch_group_msg_history(group_id, count=HISTORY_PAGE_SIZE, message_seq=int(seq), reverse_order=True)
        return list(collected.values())

    @staticmethod
    def _normalize_history_item(item: dict[str, Any]) -> dict[str, Any] | None:
        """NapCat 历史消息 → 聚合统一结构（跳过机器人自己的消息与空消息）"""
        user_id = item.get("user_id")
        ts = item.get("time")
        if user_id is None or not ts:
            return None
        if user_id == item.get("self_id"):
            return None  # 跳过机器人自己发的消息
        text_parts: list[str] = []
        images = 0
        ats = 0
        for segment in item.get("message") or []:
            if not isinstance(segment, dict):
                continue
            seg_type = segment.get("type")
            data = segment.get("data") or {}
            if seg_type == "text":
                text_parts.append(str(data.get("text", "")))
            elif seg_type in ("image", "mface", "face"):
                images += 1
            elif seg_type == "at":
                ats += 1
        text = "".join(text_parts).strip()
        if not text and not images and not ats:
            return None
        sender = item.get("sender") or {}
        return {
            "user_id": int(user_id),
            "nickname": str(sender.get("nickname") or user_id),
            "text": text[:500],
            "images": images,
            "ats": ats,
            "ts": int(ts),
            "local_time": datetime.fromtimestamp(int(ts)),
            "group_name": str(item.get("group_name") or ""),
        }

    @staticmethod
    def _normalize_db_row(row: Any) -> dict[str, Any]:
        """本地记录行 → 聚合统一结构"""
        local_time = utc_to_local(row.created_time)
        return {
            "user_id": int(row.user_id),
            "nickname": row.nickname or str(row.user_id),
            "text": row.text or "",
            "images": int(row.images or 0),
            "ats": int(row.ats or 0),
            "ts": int(local_time.timestamp()),
            "local_time": local_time,
            "group_name": row.group_name or "",
        }

    # ── 聚合统计 ──

    def _aggregate(self, messages: list[dict[str, Any]], *, days: int) -> dict[str, Any]:
        """把归一化消息聚合成报告数据（计数 / 时段 / 榜单 / 头衔 / 词云语料）"""
        users: dict[int, dict[str, Any]] = {}
        hourly = [0] * 24
        first_of_day: dict[Any, tuple[datetime, int]] = {}
        texts: list[str] = []
        images_total = 0
        prev_text = ""
        group_name = ""
        for item in messages:
            local_time: datetime = item["local_time"]
            hour = local_time.hour
            hourly[hour] += 1
            text = item["text"]
            if text:
                texts.append(text)
            images_total += item["images"]
            if item["group_name"]:
                group_name = item["group_name"]  # 按时间升序遍历，最终保留最新群名
            user = users.setdefault(
                item["user_id"],
                {
                    "user_id": item["user_id"],
                    "nickname": item["nickname"],
                    "count": 0,
                    "night": 0,
                    "images": 0,
                    "ats": 0,
                    "questions": 0,
                    "max_len": 0,
                    "repeats": 0,
                    "first_of_day": 0,
                    "first_time": None,
                },
            )
            user["nickname"] = item["nickname"] or user["nickname"]  # 昵称取最新一条（列表按时间升序）
            user["count"] += 1
            if hour < 6:
                user["night"] += 1
            user["images"] += item["images"]
            user["ats"] += item["ats"]
            user["questions"] += text.count("?") + text.count("？")
            user["max_len"] = max(user["max_len"], len(text))
            if text and text == prev_text:
                user["repeats"] += 1
            prev_text = text
            day_key = local_time.date()
            # 「早起鸟」只认上午时段（5:00-12:00）的第一条，避免凌晨夜猫子抢走称号
            if 5 <= hour < 12 and day_key not in first_of_day:
                first_of_day[day_key] = (local_time, item["user_id"])
        for _day, (when, user_id) in first_of_day.items():
            user = users.get(user_id)
            if user is None:
                continue
            user["first_of_day"] += 1
            if user["first_time"] is None or when < user["first_time"]:
                user["first_time"] = when

        ranking = sorted(users.values(), key=lambda u: (-u["count"], u["user_id"]))
        peak_hour = max(range(24), key=lambda h: hourly[h]) if messages else 0
        title_pairs = self._assign_titles(users)
        title_by_user: dict[int, str] = {}
        for title, user_id in title_pairs:
            title_by_user.setdefault(user_id, title)  # 榜单纯展示优先级最高的头衔

        now_local = datetime.now()
        if days <= 1:
            date_label = now_local.strftime("%Y-%m-%d") + " · 周" + "一二三四五六日"[now_local.weekday()]
        else:
            start_local = now_local - timedelta(days=days - 1)
            date_label = f"{start_local.strftime('%m-%d')} ~ {now_local.strftime('%m-%d')}"

        return {
            "total": len(messages),
            "users": len(users),
            "hourly": hourly,
            "peak_hour": peak_hour,
            "ranking": ranking[:TOP_N],
            "titles": [(title, users[user_id]["nickname"]) for title, user_id in title_pairs],
            "title_by_user": title_by_user,
            "texts": texts,
            "images_total": images_total,
            "days": days,
            "group_name": group_name,
            "date_label": date_label,
            "hot_words": [],
        }

    def _assign_titles(self, users: dict[int, dict[str, Any]]) -> list[tuple[str, int]]:
        """头衔引擎：按各维度「最」值授予；每人最多 2 个，含最低门槛"""
        if len(users) < 2:
            return []
        assigned: list[tuple[str, int]] = []
        held: Counter = Counter()

        def pick(title: str, metric: str, minimum: int) -> None:
            candidates = [u for u in users.values() if u[metric] >= minimum]
            if not candidates:
                return
            candidates.sort(key=lambda u: (-u[metric], u["user_id"]))
            for candidate in candidates:
                if held[candidate["user_id"]] < 2:
                    held[candidate["user_id"]] += 1
                    assigned.append((title, candidate["user_id"]))
                    return

        pick("话痨之王", "count", TITLE_MIN_MESSAGES)
        pick("夜猫子", "night", 5)
        pick("复读机", "repeats", 3)
        pick("表情包富翁", "images", 10)
        pick("召唤师", "ats", 5)
        pick("好奇宝宝", "questions", 5)
        pick("小作文作家", "max_len", 40)

        # 早起鸟：抢到「当天上午（5-12 点）第一条消息」次数最多（并列取更早者）
        early = [u for u in users.values() if u["first_of_day"] > 0]
        early.sort(key=lambda u: (-u["first_of_day"], u["first_time"] or datetime.max, u["user_id"]))
        for candidate in early:
            if held[candidate["user_id"]] < 2:
                held[candidate["user_id"]] += 1
                assigned.append(("早起鸟", candidate["user_id"]))
                break
        # 潜水冠军：活跃成员中发言最少（成员太少时不给）
        if len(users) >= 5:
            for candidate in sorted(users.values(), key=lambda u: (u["count"], u["user_id"])):
                if held[candidate["user_id"]] < 2:
                    held[candidate["user_id"]] += 1
                    assigned.append(("潜水冠军", candidate["user_id"]))
                    break
        return assigned

    # ── 词云分词 ──

    def _word_freq(self, texts: list[str]) -> Counter:
        """jieba 分词并统计词频（首次调用初始化词库）"""
        if not self._jieba_ready:
            jieba.setLogLevel(logging.WARNING)
            jieba.initialize()
            self._jieba_ready = True
        freq: Counter = Counter()
        for text in texts[:5000]:
            freq.update(_tokenize(text))
        return freq

    def _build_wordcloud(self, freq: Counter, *, width: int, height: int) -> Image.Image | None:
        """生成词云图（词量不足或字体缺失时返回 None，卡片跳过该区块）"""
        if sum(freq.values()) < 15:
            return None
        font_path = self._font_path(bold=True)
        if not font_path:
            return None
        cloud = WordCloud(
            font_path=font_path,
            width=width,
            height=height,
            background_color="#F2F9FF",
            max_words=60,
            min_font_size=12,
            prefer_horizontal=0.9,
            collocations=False,
            margin=8,
            color_func=lambda *args, **kwargs: random.choice(WORD_COLORS),
        )
        cloud.generate_from_frequencies(dict(freq.most_common(60)))
        return cloud.to_image()

    # ── AI 点评 ──

    async def _ai_comment(self, ctx: MessageSourceContext, stats: dict[str, Any], label: str) -> str:
        """用机器人已配置的 AI 写一段点评（失败/超时返回空串，卡片自动跳过该区块）"""
        try:
            config = await ctx.host.get_ai_runtime_config()
            if not config or not config.get("enabled"):
                return ""
            model = str(config.get("model") or "")
            api_key = str(config.get("api_key") or "")
            if not model or not api_key:
                return ""
            llm = build_chat_model({**config, "temperature": 0.9}, timeout=45, max_retries=0)
            rule = (
                "【特别任务】用户会给你一份群聊日报的统计数据。请用 1~2 句话（不超过 60 字）点评这份数据，"
                "口语化、有梗、可轻微吐槽；不要罗列数据、不要换行、不要 Markdown 符号、不要调用任何工具。"
            )
            system_text = str(config.get("system_prompt") or "").strip()
            messages = [SystemMessage(content=f"{system_text}\n\n{rule}" if system_text else rule)]
            messages.append(HumanMessage(content=self._stats_brief(stats, label)))
            reply = await asyncio.wait_for(llm.ainvoke(messages), timeout=45)
            text = reply.text.strip().replace("\n", " ")
            return text[:80]
        except Exception as e:  # noqa: BLE001
            logger.warning("群日报 AI 点评跳过: {}", e)
            return ""

    @staticmethod
    def _stats_brief(stats: dict[str, Any], label: str) -> str:
        """给 AI 的紧凑数据摘要"""
        top3 = "、".join(f"{u['nickname']}({u['count']}条)" for u in stats["ranking"][:3])
        title_line = "、".join(f"{title}:{name}" for title, name in stats["titles"][:6])
        word_line = "、".join(stats.get("hot_words", [])[:8])
        peak = f"{stats['peak_hour']:02d}:00" if stats["total"] else "—"
        return (
            f"【{label}数据】统计范围：最近 {stats['days']} 天 | 总消息 {stats['total']} 条 | 参与 {stats['users']} 人 | "
            f"图片/表情 {stats['images_total']} 张 | 峰值时段 {peak} | 发言前三：{top3} | 头衔：{title_line} | 热词：{word_line}"
        )

    # ── 字体 ──

    def _font_path(self, bold: bool = False) -> str | None:
        """解析中文字体路径：系统字体优先，附 petpet 自带 MiSans 兜底"""
        if bold in self._font_paths:
            return self._font_paths[bold]
        candidates: list[str] = []
        if bold:
            candidates.append(r"C:\Windows\Fonts\msyhbd.ttc")
            candidates.append("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")
            candidates.append("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc")
        candidates.extend(
            [
                r"C:\Windows\Fonts\msyh.ttc",
                r"C:\Windows\Fonts\simhei.ttf",
                r"C:\Windows\Fonts\simsun.ttc",
                # Linux 常见中文字体（精简镜像默认没有 /usr/share/fonts，命中不到就走下面的自带字体兜底）
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                # 勿加 DejaVu 等非 CJK 字体：宿主机 Ubuntu 自带的 fonts-dejavu 会抢先命中 → 中文乱码
            ]
        )
        plugin_dir = getattr(self.context, "plugin_dir", None)
        if plugin_dir:
            candidates.append(str(Path(plugin_dir).parent / "petpet" / "data" / "fonts" / "MiSans-Bold.ttf"))
        resolved = next((path for path in candidates if Path(path).is_file()), None)
        self._font_paths[bold] = resolved
        return resolved

    # ── 卡片渲染 ──

    def _render(self, stats: dict[str, Any], label: str, comment: str, freq: Counter) -> bytes:
        """渲染整张日报卡片（鲸鱼娘主题：靛蓝渐变头部 + 立绘 + 白色圆角卡片），返回 JPEG 字节"""
        width = 800
        margin = 40
        header_h = 188
        canvas = Image.new("RGB", (width, 2400), PAGE_BG)
        draw = ImageDraw.Draw(canvas)

        def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
            key = (bold, size)
            if key not in self._fonts:
                path = self._font_path(bold)
                self._fonts[key] = ImageFont.truetype(path, size) if path else ImageFont.load_default()
            return self._fonts[key]

        def section(title: str, right_text: str = "") -> None:
            nonlocal y
            draw.rounded_rectangle([margin, y + 4, margin + 13, y + 17], radius=4, fill=PRIMARY)
            draw.text((margin + 26, y - 3), title, font=font(26, True), fill=INK)
            if right_text:
                draw.text((width - margin, y + 8), right_text, font=font(16), fill=MUTED, anchor="ra")
            y += 46

        # ── 头部（靛蓝→宝蓝渐变 + 气泡 + 波浪 + 鲸鱼娘立绘）──
        header = ocean_header(width, header_h, subject=load_whale_girl(166), subject_right=margin - 16)
        canvas.paste(header, (0, 0), header)
        draw.text((margin + 4, 44), label, font=font(42, True), fill=WHITE)
        subtitle = f"{stats['group_name']} · {stats['date_label']}" if stats.get("group_name") else stats["date_label"]
        draw.text((margin + 6, 104), subtitle, font=font(19), fill="#CBDCF7")
        y = header_h + 26

        # ── 指标卡 ──
        chip_w = (width - 2 * margin - 24) // 3
        metrics = [
            ("总消息", f"{stats['total']} 条"),
            ("活跃人数", f"{stats['users']} 人"),
            ("峰值时段", f"{stats['peak_hour']:02d}:00" if stats["total"] else "—"),
        ]
        for index, (metric_label, value) in enumerate(metrics):
            x = margin + index * (chip_w + 12)
            draw.rounded_rectangle([x, y, x + chip_w, y + 86], radius=18, fill=WHITE, outline=LINE, width=1)
            draw.ellipse([x + 22, y + 19, x + 30, y + 27], fill=SKY)
            draw.text((x + 38, y + 14), metric_label, font=font(18), fill=MUTED)
            draw.text((x + 24, y + 44), value, font=font(32, True), fill=INK)
        y += 86 + 36

        # ── 活跃榜 ──
        section("今日活跃榜" if stats["days"] <= 1 else "本周活跃榜")
        rank_colors = ["#E2A23A", "#9FB2C4", "#C98A5B", "#BCD3E6", "#BCD3E6"]
        for rank, user in enumerate(stats["ranking"], start=1):
            row_h = 62
            draw.rounded_rectangle([margin, y, width - margin, y + row_h], radius=16, fill=WHITE, outline=LINE, width=1)
            cy = y + row_h // 2
            radius = 18
            draw.ellipse([margin + 24 - radius, cy - radius, margin + 24 + radius, cy + radius], fill=rank_colors[min(rank - 1, 4)])
            draw.text((margin + 24, cy), str(rank), font=font(18, True), fill="#FFFFFF", anchor="mm")
            draw.text((margin + 60, cy), str(user["nickname"])[:12], font=font(22), fill=INK, anchor="lm")
            count_text = f"{user['count']} 条"
            draw.text((width - margin - 22, cy), count_text, font=font(20), fill=MUTED, anchor="rm")
            title_name = stats["title_by_user"].get(user["user_id"])
            if title_name:
                tag_w = int(draw.textlength(title_name, font=font(18))) + 28
                tag_right = width - margin - 22 - int(draw.textlength(count_text, font=font(20))) - 16
                tag_left = tag_right - tag_w
                draw.rounded_rectangle([tag_left, cy - 17, tag_right, cy + 17], radius=17, fill=MIST)
                draw.text(((tag_left + tag_right) / 2, cy), title_name, font=font(18), fill=PRIMARY, anchor="mm")
            y += row_h + 10
        y += 24

        # ── 特别头衔 ──
        if stats["titles"]:
            section("特别头衔")
            title_chip_w = (width - 2 * margin - 36) // 4
            items = stats["titles"]
            for offset in range(0, len(items), 4):
                for column, (title_name, nickname) in enumerate(items[offset : offset + 4]):
                    x = margin + column * (title_chip_w + 12)
                    draw.rounded_rectangle([x, y, x + title_chip_w, y + 68], radius=16, fill=MIST)
                    draw.text((x + 16, y + 12), title_name, font=font(19, True), fill=PRIMARY)
                    draw.text((x + 16, y + 42), str(nickname)[:8], font=font(16), fill=BODY)
                y += 78
            y += 18

        # ── 热词云（圆角卡片）──
        section("热词云")
        cloud_img = self._build_wordcloud(freq, width=width - 2 * margin, height=260)
        if cloud_img is not None:
            cloud_rgb = cloud_img.convert("RGB")
            mask = Image.new("L", cloud_rgb.size, 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, cloud_rgb.width - 1, cloud_rgb.height - 1], radius=18, fill=255)
            canvas.paste(cloud_rgb, (margin, y), mask)
            draw.rounded_rectangle([margin, y, width - margin, y + cloud_rgb.height], radius=18, outline=LINE, width=1)
            y += cloud_rgb.height + 28
        else:
            draw.rounded_rectangle([margin, y, width - margin, y + 92], radius=16, fill=WHITE, outline=LINE, width=1)
            draw.text((width / 2, y + 46), "消息太少，暂不生成词云", font=font(20), fill=MUTED, anchor="mm")
            y += 92 + 28

        # ── 时段分布 ──
        peak = stats["peak_hour"]
        section("时段分布", f"最活跃 {peak:02d}:00 - {peak:02d}:59" if stats["total"] else "")
        bar_gap = 4
        bar_w = (width - 2 * margin - 23 * bar_gap) // 24
        base_y = y + 130
        top_count = max(stats["hourly"]) or 1
        for hour in range(24):
            count = stats["hourly"][hour]
            bar_h = max(int(count / top_count * 118), 4)
            x = margin + hour * (bar_w + bar_gap)
            if count == 0:
                color = "#E6F0F9"
            elif hour == peak:
                color = PRIMARY
            elif count >= top_count * 0.6:
                color = SKY
            else:
                color = "#B9DCF5"
            draw.rounded_rectangle([x, base_y - bar_h, x + bar_w, base_y], radius=4, fill=color)
        draw.text((margin, base_y + 14), "0 点", font=font(16), fill=MUTED)
        draw.text((margin + (width - 2 * margin) // 2, base_y + 14), "12 点", font=font(16), fill=MUTED, anchor="ma")
        draw.text((width - margin, base_y + 14), "23 点", font=font(16), fill=MUTED, anchor="ra")
        y = base_y + 48

        # ── AI 点评（可选，浅蓝气泡）──
        if comment:
            section("本鱼点评")
            lines = self._wrap_text(draw, comment, font(20), width - 2 * margin - 60)
            box_h = 44 + len(lines) * 30 + 18
            draw.rounded_rectangle([margin, y, width - margin, y + box_h], radius=18, fill="#E9F4FE")
            draw.rounded_rectangle([margin + 6, y + 14, margin + 12, y + box_h - 14], radius=3, fill=CYAN)
            draw.text((margin + 30, y + 14), "本鱼点评 · AI 生成", font=font(17, True), fill=PRIMARY)
            text_y = y + 44
            for line in lines:
                draw.text((margin + 30, text_y), line, font=font(20), fill=BODY)
                text_y += 30
            y += box_h + 26

        # ── 页脚 ──
        draw.text((width / 2, y + 6), f"数据截至 {datetime.now():%H:%M} · 由 WhaleChan 自动生成", font=font(16), fill="#9AA6B2", anchor="ma")
        y += 44

        canvas = canvas.crop([0, 0, width, min(y + 16, canvas.height)])
        buffer = BytesIO()
        canvas.save(buffer, format="JPEG", quality=88)
        return buffer.getvalue()

    @staticmethod
    def _wrap_text(draw: ImageDraw.ImageDraw, text: str, text_font: Any, max_width: int) -> list[str]:
        """按像素宽度逐字折行（中文场景）"""
        lines: list[str] = []
        line = ""
        for char in text:
            if draw.textlength(line + char, font=text_font) <= max_width:
                line += char
            else:
                lines.append(line)
                line = char
        if line:
            lines.append(line)
        return lines or [""]
