"""AI 表情包回复插件：AI 根据对话情绪智能发送表情包图片。

表情包图片放在本插件 ``images/`` 目录，含义/标签配置在 ``emojis.json``（由后台
「表情包」管理页维护：上传图片 + 配置含义）。AI 在对话中根据用户情绪智能调用
``send_emoji`` 发送匹配的表情包。

数据约定：
- ``emojis.json`` 形如 ``{"emojis": [{"file": "笑.png", "meaning": "笑", "tags": ["开心", "哈哈"]}]}``；
- ``meaning``：表情表达的含义（笑 / 疑问 / 生气 / 点赞 ...），AI 据其判断；
- ``tags``：可选补充关键词（同义/近义），扩大匹配范围；
- 匹配：优先精确匹配 meaning，再模糊匹配 meaning/tags，命中多张则随机一张。
"""

import asyncio
import base64
import json
import random
import re
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.emoji_intent import is_collection_request
from app.modules.qqbot.emoji.service import image_file_hashes

# 配置文件名 / 图片目录名 / 配置缓存失效时间（后台改动后最多几秒内生效）
_CONFIG_FILE = "emojis.json"
_IMAGES_DIR = "images"
_CACHE_TTL = 5.0


class AiEmojiPlugin(QQPlugin):
    """AI 表情包回复插件"""

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._base: Path = Path(context.plugin_dir)
        self._config_mtime: float = 0.0
        self._emojis: list[dict[str, Any]] = []
        self._sent: OrderedDict[str, deque[str]] = OrderedDict()

    # ── 配置加载（mtime 缓存，后台改动自动生效） ──

    def _load_emojis(self) -> list[dict[str, Any]]:
        config_path = self._base / _CONFIG_FILE
        try:
            mtime = config_path.stat().st_mtime_ns
        except OSError:
            return self._emojis
        if mtime == self._config_mtime:
            return self._emojis
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            emojis = [e for e in (data.get("emojis") or []) if isinstance(e, dict) and e.get("file")
                      and e.get("enabled", True) and e.get("status", "pending" if e.get("source") == "collected" else "ready") == "ready"]
            self._emojis = emojis
            self._config_mtime = mtime
        except (json.JSONDecodeError, OSError) as e:
            logger.warning("ai_emoji 配置解析失败（沿用旧缓存）: {}", e)
        return self._emojis

    # ── 命令 ──

    @command("表情包", help="按含义发送表情包", usage="#表情包 笑")
    async def cmd_emoji(self, ctx: CommandContext) -> str | None:
        meaning = ctx.args_text.strip() if ctx.args_text else ""
        if not meaning:
            await ctx.reply("用法：#表情包 <含义>（如：#表情包 笑）")
            return None
        return await self._send_by_emotion(ctx, meaning)

    # ── AI 工具 ──

    @ai_tool(
        name="send_emoji",
        description=(
            "从可用图库发送表情。仅当用户要现在发送或适合主动互动时使用；收藏/以后用某张图不是发送请求。"
            "用户给了图片 MD5 编号时直接传 image_id，不要按情绪另选；否则先用 search_emoji 按场景查找，核对语气和场景后指定图片。"
            "开心打招呼用开心，被逗乐用大笑，被调侃用委屈或生气，难过用哭泣，没听懂用疑惑，"
            "吐槽用无语，被夸用害羞，亲昵用喜欢，安慰用抱抱，鼓励用加油，道谢用谢谢，"
            "答应用收到，睡前用晚安，饿了用干饭，小骄傲用得意。"
            "参数 emotion：想表达的情绪或含义（中文，如「开心」「生气」「干饭」），"
            "可先用 list_emoji_emotions 查询当前支持的全部含义；找不到匹配时返回可用含义提示。"
        ),
    )
    async def tool_send_emoji(self, emotion: str = "", image_id: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        if is_collection_request(ctx.direct_message):
            return "本轮用户要收藏或以后使用指定图片，不要从图库发送其他表情。"
        if image_id:
            rows = self._load_emojis()
            number = image_id.strip().casefold().removeprefix("md5:")
            item = next((row for row in rows if row["file"] == image_id), None)
            if item is None and re.fullmatch(r"[0-9a-f]{32}", number):
                matches = await asyncio.to_thread(self._match_md5, rows, number)
                if len(matches) > 1:
                    return "这个 MD5 编号匹配到不同图片，请用文件名精确指定。"
                item = next(iter(matches.values()), None)
            return await self._send_item(ctx, item) if item else "该图片不在可用图库（可能待确认、已禁用或已删除），请重新搜索。"
        return await self._send_by_emotion(ctx, emotion)

    def _match_md5(self, rows: list[dict[str, Any]], number: str) -> dict[str, dict[str, Any]]:
        directory = self._base / _IMAGES_DIR
        matches = {}
        for row in rows:
            path = directory / str(row["file"])
            if not path.resolve().is_relative_to(directory.resolve()):
                continue
            hashes = image_file_hashes(path)
            if hashes and hashes[0] == number:
                matches.setdefault(hashes[1], row)
        return matches

    @ai_tool(name="search_emoji", description="按当前聊天情绪、意图和场景搜索可用表情，返回最多5张具体图片编号、画面、文字、语气、适用和不适用场景。只选符合场景的一张，再调用 send_emoji(image_id=编号)。反讽和真诚夸奖不能混用；没有合适候选就用文字。")
    async def tool_search_emoji(self, query: str) -> str:
        if get_ai_tool_context() is None:
            return "该工具只能在 QQ 对话中调用"
        key = query.strip().casefold()[:300]
        if not key:
            return "请提供具体的聊天情绪或使用场景"
        words = set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,}", key))
        words.update(key[index:index + 2] for index in range(len(key) - 1) if all("\u4e00" <= char <= "\u9fff" for char in key[index:index + 2]))
        def score(item):
            fields = [(item.get("meaning", ""), 6), (" ".join(item.get("tags", [])), 5), (item.get("tone", ""), 3), (item.get("usage", ""), 2), (item.get("description", ""), 1), (item.get("ocr", ""), 1)]
            return sum(weight * sum(word in str(value).casefold() for word in words) for value, weight in fields)
        ranked = sorted(((score(item), item) for item in self._load_emojis()), key=lambda row: row[0], reverse=True)
        ctx = get_ai_tool_context()
        recent = self._sent.get(self._conversation(ctx), [])
        rows = [{"image_id": item["file"], **{field: item.get(field, "") for field in ("meaning", "description", "ocr", "tone", "usage", "avoid")}, "tags": item.get("tags", []), "recently_sent": item["file"] in recent} for points, item in ranked if points > 0][:5]
        return json.dumps({"candidates": rows, "hint": "先核对语气和不适用场景；优先选没刚发过的图，拿不准不发送。"}, ensure_ascii=False)

    @ai_tool(
        name="list_emoji_emotions",
        description="列出当前所有可用的表情包含义（供 send_emoji 的 emotion 参数参考）",
    )
    async def tool_list_emotions(self) -> str:
        emojis = self._load_emojis()
        if not emojis:
            return "暂无可用的表情包（请在后台「表情包」页上传图片并配置含义）"
        meanings = sorted({str(e.get("meaning", "")) for e in emojis if e.get("meaning")})
        return "可用表情含义：" + "、".join(meanings)

    # ── 匹配与发送 ──

    async def _send_by_emotion(self, ctx: Any, emotion: str) -> str:
        emojis = self._load_emojis()
        if not emojis:
            return "暂无可用的表情包（请在后台「表情包」页上传图片并配置含义）"
        matched = self._match(emotion, emojis)
        if not matched:
            available = sorted({str(e.get("meaning", "")) for e in emojis if e.get("meaning")})
            return f"没有匹配「{emotion}」的表情包，可用含义：{'、'.join(available)}"
        recent = self._sent.get(self._conversation(ctx), [])
        item = random.choice([item for item in matched if item["file"] not in recent] or matched)
        return await self._send_item(ctx, item)

    @staticmethod
    def _conversation(ctx) -> str:
        return f"group:{getattr(ctx, 'group_id', None)}" if getattr(ctx, "group_id", None) else f"private:{getattr(ctx, 'user_id', 0)}"

    async def _send_item(self, ctx, item: dict) -> str:
        path = self._base / _IMAGES_DIR / str(item["file"])
        if not path.is_file() or not path.resolve().is_relative_to((self._base / _IMAGES_DIR).resolve()):
            return f"表情包图片缺失：{item['file']}"
        data = base64.b64encode(path.read_bytes()).decode()
        await ctx.reply_segments([{"type": "image", "data": {"file": f"base64://{data}"}}])
        key = self._conversation(ctx)
        self._sent.setdefault(key, deque(maxlen=3)).append(item["file"])
        self._sent.move_to_end(key)
        while len(self._sent) > 200:
            self._sent.popitem(last=False)
        return f"已发送「{item.get('meaning') or item['file']}」表情包"

    @staticmethod
    def _match(emotion: str, emojis: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """按含义匹配：先精确匹配 meaning，再模糊匹配 meaning/tags。"""
        key = (emotion or "").strip()
        if not key:
            return []
        exact = [e for e in emojis if e.get("meaning") == key]
        if exact:
            return exact

        def hit(e: dict[str, Any]) -> bool:
            meaning = str(e.get("meaning", ""))
            tags = [str(t) for t in (e.get("tags") or [])]
            return any(key in h or h in key for h in [meaning, *tags] if h)

        return [e for e in emojis if hit(e)]
