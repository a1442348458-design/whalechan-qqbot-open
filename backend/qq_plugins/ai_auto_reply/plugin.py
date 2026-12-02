"""AI 概率自动回复插件：群聊普通消息按概率触发 AI 自动冒泡回复。

概率优先读取「机器人管理 → AI 聊天」配置的 ``auto_reply_probability``
（配置缺失 / 读取失败时回退到 ``DEFAULT_PROBABILITY``；``0`` 表示关闭）。

通过「消息兜底钩子」``on_fallback`` 接管未被命令 / 关键词命中、也非 @机器人 /
私聊的群聊普通消息。

黑白名单：复用插件框架统一名单机制——在「插件列表」页为本插件设置黑/白名单，
即可控制哪些群 / 人会被概率自动回复（名单校验由框架在调用 ``on_fallback`` 前统一
完成，本插件无需重复检查）。停用本插件即关闭概率自动回复。
"""

import random
import time
from typing import Any

from loguru import logger

from app.modules.qqbot.core.base import AiToolContext, QQPlugin

# 配置缺失 / 读取失败时的默认概率（0~1）
DEFAULT_PROBABILITY = 0.05

# 概率配置缓存时长（秒）：避免每条群消息都查库；后台改配置后最多滞后这么久生效
PROBABILITY_CACHE_SECONDS = 10.0


class AiAutoReplyPlugin(QQPlugin):
    """AI 概率自动回复插件"""

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._probability: float | None = None  # 上次读到的概率（None=尚未读取）
        self._probability_expire: float = 0.0  # 缓存过期时间（time.monotonic 基准）

    async def on_fallback(self, ctx: AiToolContext) -> bool:
        """群聊普通消息按概率触发 AI 自动回复。"""
        probability = await self._get_probability(ctx)
        if probability <= 0 or random.random() >= probability:
            return False
        text = (getattr(ctx.message, "plain_text", "") or "").strip()
        if not text and any(seg.type == "image" for seg in ctx.message.message):
            text = "[图片]"
        if not text:
            return False
        return await ctx.host.trigger_ai_reply(ctx.message, text)

    async def _get_probability(self, ctx: AiToolContext) -> float:
        """取概率值：机器人配置 ``auto_reply_probability`` > 默认 5%（带短缓存）。"""
        now = time.monotonic()
        if self._probability is not None and now < self._probability_expire:
            return self._probability

        value = DEFAULT_PROBABILITY
        try:
            config = await ctx.host.get_ai_runtime_config()
            raw = (config or {}).get("auto_reply_probability")
            if raw is not None:
                value = float(raw)
        except Exception as e:  # noqa: BLE001
            logger.warning("ai_auto_reply 读取概率配置失败，本次使用默认 {}: {}", DEFAULT_PROBABILITY, e)
        value = min(max(value, 0.0), 1.0)
        self._probability = value
        self._probability_expire = now + PROBABILITY_CACHE_SECONDS
        return value
