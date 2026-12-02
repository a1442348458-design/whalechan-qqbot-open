"""消息分发层：按统一消息的类型路由到注册的处理器。

职责边界：
- 本模块只负责「注册 + 分发」，不管理连接、不解析协议、不实现具体业务：
  - 具体业务由使用方通过处理器（handler）注入；
  - 内置处理器（落库 / 回显）以工厂函数形式提供，由服务层按配置装配。
"""

import inspect
from collections.abc import Awaitable, Callable
from typing import Protocol

from app.core.logger import logger

from .message import (
    GroupMessage,
    PrivateMessage,
    UnifiedMessage,
)

#: 处理器签名：接收统一消息；支持同步或异步实现
MessageHandlerFunc = Callable[[UnifiedMessage], Awaitable[None] | None]

#: 通配类型：注册后接收所有类型的消息
WILDCARD = "*"


class HandlerContext(Protocol):
    """内置处理器所需的上下文能力（由 service 实现，避免反向依赖）"""

    async def record_message(self, message: UnifiedMessage) -> None:
        """记录一条接收到的消息"""
        ...

    async def send_text(
        self,
        text: str,
        *,
        group_id: int | None = None,
        user_id: int | None = None,
        reply_to: int | None = None,
    ) -> object:
        """发送文本消息"""
        ...

    async def send_segments(
        self,
        segments: list[dict],
        *,
        group_id: int | None = None,
        user_id: int | None = None,
    ) -> object:
        """发送消息段数组"""
        ...


class MessageDispatcher:
    """消息分发器：注册表 + 按类型分发（异常隔离）。"""

    def __init__(self) -> None:
        self._handlers: dict[str, list[MessageHandlerFunc]] = {}

    # ── 注册 ──────────────────────────────────────────────────────────

    def register(self, message_type: str, handler: MessageHandlerFunc) -> None:
        """注册处理器。

        Args:
            message_type: 消息类型（group/private/heartbeat/meta/unknown）或 ``"*"`` 通配。
            handler: 处理器函数，支持同步或 async。
        """
        self._handlers.setdefault(message_type, []).append(handler)

    def unregister(self, message_type: str, handler: MessageHandlerFunc) -> bool:
        """注销指定处理器；返回是否移除成功。"""
        handlers = self._handlers.get(message_type)
        if not handlers or handler not in handlers:
            return False
        handlers.remove(handler)
        return True

    def clear(self) -> None:
        """清空全部处理器（停止服务或测试用）"""
        self._handlers.clear()

    @property
    def handler_count(self) -> int:
        return sum(len(items) for items in self._handlers.values())

    # ── 分发 ──────────────────────────────────────────────────────────

    async def dispatch(self, message: UnifiedMessage) -> int:
        """按 ``message.message_type`` 分发；返回实际执行的处理器数量。

        单个处理器抛出异常不会阻断其他处理器（异常隔离 + 日志）。
        """
        targets = [*self._handlers.get(message.message_type, []), *self._handlers.get(WILDCARD, [])]
        executed = 0
        for handler in targets:
            executed += 1
            try:
                result = handler(message)
                # 兼容同步/异步处理器：仅当返回可等待对象时才 await
                if inspect.isawaitable(result):
                    await result
            except Exception as e:
                logger.exception(
                    "消息处理器执行失败: type={} handler={} error={}",
                    message.message_type,
                    getattr(handler, "__name__", repr(handler)),
                    e,
                )
        return executed


# ================================================= #
# ******************* 内置处理器 ******************* #
# ================================================= #


def create_record_handler(context: HandlerContext) -> MessageHandlerFunc:
    """落库处理器：把收到的群聊 / 私聊消息写入数据库。"""

    async def record_handler(message: UnifiedMessage) -> None:
        await context.record_message(message)

    record_handler.__name__ = "builtin_record_handler"
    return record_handler


def create_echo_handler(context: HandlerContext) -> MessageHandlerFunc:
    """回显处理器（联调用）：收到文本消息后原文回复到来源会话。

    仅对他人发送的消息生效（``is_self_sent`` 过滤），避免自问自答死循环。
    """

    async def echo_handler(message: UnifiedMessage) -> None:
        if isinstance(message, GroupMessage):
            if message.is_self_sent:
                return
            text = message.plain_text or message.raw_message
            if text:
                await context.send_text(f"[echo] {text}", group_id=message.group_id)
        elif isinstance(message, PrivateMessage):
            if message.is_self_sent:
                return
            text = message.plain_text or message.raw_message
            if text:
                await context.send_text(f"[echo] {text}", user_id=message.user_id)

    echo_handler.__name__ = "builtin_echo_handler"
    return echo_handler
