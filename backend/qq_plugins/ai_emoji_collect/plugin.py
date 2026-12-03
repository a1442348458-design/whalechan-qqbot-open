"""仅在用户明确请求收藏时识图并保存（群聊需 @）；普通图片只暂存链接。"""

import asyncio
import json
import re
from collections import OrderedDict
from time import monotonic
from typing import Any

import httpx

from app.core.logger import logger
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import MessageSourceContext, QQPlugin, ai_tool, get_ai_tool_context
from app.modules.qqbot.core.emoji_intent import is_collection_request
from app.modules.qqbot.core.image_input import qq_image_url
from app.modules.qqbot.emoji.service import EmojiService


class AiEmojiCollectPlugin(QQPlugin):
    def __init__(self, meta, context) -> None:
        super().__init__(meta, context)
        self._recent: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._collecting: set[str] = set()

    @staticmethod
    def _key(ctx: MessageSourceContext) -> str:
        return f"{ctx.message.self_id}:group:{ctx.group_id}" if ctx.is_group else f"{ctx.message.self_id}:private:{ctx.user_id}"

    _image_url = staticmethod(qq_image_url)

    def _attached_candidates(self, ctx: MessageSourceContext, now: float) -> list[dict]:
        items = []
        for index, seg in enumerate(ctx.message.message):
            if seg.type != "image":
                continue
            url = self._image_url(seg.data)
            if not url or len(url) > 8192:
                continue
            items.append({"id": f"{ctx.message_id}:{index}", "message_id": ctx.message_id, "conversation": self._key(ctx), "url": url,
                          "summary": str(seg.data.get("summary") or "").strip("[] ")[:64],
                          "user_id": ctx.user_id, "group_id": ctx.group_id, "seen_at": now})
        return items

    async def on_message(self, ctx: MessageSourceContext) -> None:
        if getattr(ctx.message, "is_self_sent", False):
            return
        now = monotonic()
        for key in [key for key, item in self._recent.items() if now - item["seen_at"] > 600]:
            self._recent.pop(key, None)
        for item in self._attached_candidates(ctx, now):
            key = f"{item['conversation']}:{item['id']}"
            self._recent[key] = item
            self._recent.move_to_end(key)
            while len(self._recent) > 500:
                self._recent.popitem(last=False)

    async def _quoted_candidates(self, ctx, message_id: int) -> list[dict]:
        """引用旧图（超出近期候选窗口）时按消息 ID 取回原图段；只认当前会话。"""
        try:
            data = await ctx.host.read_conversation_data("get_msg", {"message_id": message_id})
        except Exception as exc:
            logger.debug("读取引用图片消息失败: id={} error={}", message_id, type(exc).__name__)
            return []
        if not isinstance(data, dict):
            return []
        if ctx.is_group:
            if str(data.get("group_id")) != str(ctx.group_id):
                return []
        else:
            if data.get("message_type") != "private":
                return []
            participants = {str(data.get("user_id")), str(data.get("target_id"))}
            if str(ctx.user_id) not in participants or not participants <= {str(ctx.user_id), str(ctx.message.self_id)}:
                return []
        segments = data.get("message") or data.get("content") or []
        if not isinstance(segments, list):
            return []
        now = monotonic()
        items = []
        for index, seg in enumerate(segments):
            if not isinstance(seg, dict) or seg.get("type") != "image":
                continue
            payload = seg.get("data") if isinstance(seg.get("data"), dict) else {}
            url = self._image_url(payload)
            if not url or len(url) > 8192:
                continue
            items.append({"id": f"{message_id}:{index}", "message_id": message_id, "conversation": self._key(ctx),
                          "url": url, "summary": str(payload.get("summary") or "").strip("[] ")[:64],
                          "user_id": int(data.get("user_id") or 0), "group_id": ctx.group_id, "seen_at": now})
        return items

    async def _authorized_candidates(self, ctx) -> list[dict]:
        if not is_collection_request(ctx.direct_message):
            return []
        now = monotonic()
        if any(seg.type == "image" for seg in ctx.message.message):
            # 同条附件直接按消息和图片段编号取图；不拿同 URL 的历史消息替代。
            return self._attached_candidates(ctx, now)
        rows = [item for item in self._recent.values() if item["conversation"] == self._key(ctx) and now - item["seen_at"] <= 600]
        replies = [str(seg.data.get("id")) for seg in ctx.message.message if seg.type == "reply"]
        if replies:
            hits = [item for item in rows if str(item["message_id"]) in replies]
            if hits:
                return hits
            # 引用很早以前发的图时，近期候选里已经没有它，改为按消息 ID 实时取回。
            for reply in replies[:1]:
                if reply.lstrip("-").isdigit():
                    fetched = await self._quoted_candidates(ctx, int(reply))
                    if fetched:
                        return fetched
            return []
        own = [item for item in rows if item["user_id"] == ctx.user_id and monotonic() - item["seen_at"] <= 60]
        if not own:
            return []
        latest = own[-1]["message_id"]
        return [item for item in own if item["message_id"] == latest]

    async def _save(self, item: dict) -> tuple[dict, bool]:
        access = AccessService.instance()
        if access.is_globally_blocked(group_id=item["group_id"], user_id=item["user_id"]) or not access.check_plugin_allowed(self.meta.name, group_id=item["group_id"], user_id=item["user_id"]):
            raise ValueError("来源已被访问名单拦截")
        async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", item["url"]) as response:
                response.raise_for_status()
                if response.is_redirect:
                    raise ValueError("不接受图片重定向")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    content.extend(chunk)
                    if len(content) > 5 * 1024 * 1024:
                        raise ValueError("图片超过 5MB")
        service = EmojiService.instance()
        image = bytes(content)
        existing = await asyncio.to_thread(service.find_content, image)
        if existing is not None:
            return existing, True
        details = await service.analyze_content(image, await self.context.host.get_ai_runtime_config())
        return await service.save_collected_image(image, details["meaning"], details["tags"], group_id=item["group_id"], user_id=item["user_id"], metadata=details)

    @ai_tool(name="list_recent_emoji_images", description="仅在用户明确要求收藏/加入表情包（群聊需 @机器人）时，查询本次请求指向的图片ID。只返回同条图片、被引用图片或本人60秒内最近一次发图，不得主动收集其他图片；多图且指代不明时先询问。")
    async def list_recent_images(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None or not is_collection_request(ctx.direct_message):
            return "需要用户明确要求收藏这个表情包（群聊需 @机器人），不能主动收集。"
        rows = [{"image_id": item["id"], "sender": item["user_id"], "summary": item["summary"]} for item in await self._authorized_candidates(ctx)]
        return json.dumps(rows, ensure_ascii=False)

    @ai_tool(name="collect_emoji", description="仅在用户明确要求加入/收藏表情包（群聊需 @机器人）时调用。image_id 是 list_recent_emoji_images 返回的本轮候选编号，不是 MD5。工具先查重，新图实际识图后按置信度入库或待确认，结果会给出图库 MD5 编号。多图而用户只说这个时先请用户引用具体图片。")
    async def collect_emoji(self, image_id: str = "", meaning: str = "", tags: list[str] | None = None) -> str:
        ctx = get_ai_tool_context()
        if ctx is None or not is_collection_request(ctx.direct_message):
            return "未收藏：需要用户明确要求加入这个表情包（群聊需 @机器人）。"
        access = AccessService.instance()
        if access.is_globally_blocked(group_id=ctx.group_id, user_id=ctx.user_id) or not access.check_plugin_allowed(self.meta.name, group_id=ctx.group_id, user_id=ctx.user_id):
            return "当前用户或会话不允许收藏表情。"
        candidates = await self._authorized_candidates(ctx)
        if len(candidates) > 1 and (not image_id or not re.search(r"这些|这几张|全部|所有|都", ctx.direct_message.plain_text)):
            return "这次有多张候选图片，请单独发送要收藏的那张，或引用只含该图片的消息。"
        item = next((item for item in candidates if item["id"] == image_id), None) if image_id else candidates[0] if len(candidates) == 1 else None
        if item is None:
            return "图片不在当前会话这次请求指向的候选中，请用户带图或引用图片说收藏这个表情包（群聊需 @机器人）。"
        key = f"{self._key(ctx)}:{ctx.user_id}"
        if key in self._collecting:
            return "这位用户已有图片正在识别，请完成后再收藏下一张。"
        self._collecting.add(key)
        try:
            await ctx.reply("先核对这张表情是否已收藏；新图会识别后保存。")
            details, already_exists = await self._save(item)
        except Exception as exc:
            logger.warning("请求收藏表情失败: image={} error={}", item["id"], type(exc).__name__)
            return "未收藏：图片过期、识图失败或配置不支持视觉，请重发图片并重试；不会用协议摘要代替识图。"
        finally:
            self._collecting.discard(key)
        number = f"图片编号（MD5）：{details['image_md5']}"
        if details.get("enabled") is False or details.get("status") == "rejected":
            return f"图库已有此图，但已被后台禁用或拒绝；不会自动重新启用。\n{number}"
        if already_exists:
            state = "（待确认，确认前不会被 AI 发送）" if details.get("status") == "pending" else ""
            return f"图库已有完全相同的图片{state}，未重复收藏。\n{number}"
        if details.get("status") != "ready":
            reason = "疑似重复" if details.get("duplicate_of") else "不是通用表情或语义不确定"
            return f"「{details['meaning']}」已存入后台待确认（{reason}），确认前不会被 AI 发送。\n{number}"
        return (f"已收藏「{details['meaning']}」；语气：{details.get('tone', '')}；适用：{details.get('usage', '')}；"
                f"不适用：{details.get('avoid', '')}。\n{number}")
