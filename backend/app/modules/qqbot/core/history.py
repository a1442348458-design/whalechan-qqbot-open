"""会话聊天历史缓冲：记录各会话最近的聊天消息，供 AI 了解对话背景。

背景：AI 的 LangGraph 记忆（checkpointer）只包含「与 AI 直接发生的对话」，不含群里的
普通闲聊。机器人主动冒泡（概率自动回复）时，若只给当前这一条消息，AI 很容易接不上
话茬、答非所问。本缓冲按会话维度保留最近若干条消息（含发送者昵称），触发 AI 时拼入
上下文，让回复贴合当下的聊天语境。

实现要点：
- 每会话固定容量 deque（硬上限，防内存无限增长）+ 会话 LRU 上限；
- 读取时按「配置条数」截取——配置调整后即时生效，无需重建缓冲。
"""

from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any

# 每会话保留的硬上限（实际注入条数由机器人配置 context_message_count 决定）
BUFFER_CAPACITY = 100
# 会话数上限（超出按最久未使用清理，防内存无限增长）
MAX_CONVERSATIONS = 200


def summarize_segments(segments: list[dict[str, Any]]) -> str:
    """仅保留可读文字和媒体类型，不把图片 base64、URL 或文件路径塞入 AI 上下文。"""
    parts = []
    for segment in segments[:20]:
        kind = segment.get("type", "消息")
        data = segment.get("data") or {}
        if kind == "reply":
            continue
        if kind == "text":
            parts.append(str(data.get("text", ""))[:2000])
        elif kind == "at":
            parts.append(f"@QQ{data.get('qq', '')}")
        elif kind == "image":
            parts.append("[已发送图片，内容未解析]")
        else:
            parts.append(f"[{str(kind)[:32]}消息]")
    return "".join(parts)[:2000]


@dataclass(slots=True)
class HistoryMessage:
    """一条历史消息（发送者昵称 + QQ 号 + 文本）"""

    nickname: str
    user_id: int
    text: str


class ChatHistoryBuffer:
    """按会话维护最近的聊天消息（由 QqBotService 持有的进程内单例）。"""

    def __init__(self, *, capacity: int = BUFFER_CAPACITY, max_conversations: int = MAX_CONVERSATIONS) -> None:
        self._capacity = max(1, capacity)
        self._max_conversations = max(1, max_conversations)
        self._buffers: OrderedDict[str, deque[HistoryMessage]] = OrderedDict()

    def append(self, conversation_key: str, *, nickname: str, user_id: int = 0, text: str) -> None:
        """记录一条消息（超出容量丢弃最旧一条；会话数超限按 LRU 清理）。"""
        buffer = self._buffers.get(conversation_key)
        if buffer is None:
            buffer = deque(maxlen=self._capacity)
            self._buffers[conversation_key] = buffer
        buffer.append(HistoryMessage(nickname=nickname or "?", user_id=user_id, text=text))
        self._buffers.move_to_end(conversation_key)
        while len(self._buffers) > self._max_conversations:
            self._buffers.popitem(last=False)

    def format_recent(self, conversation_key: str, *, limit: int, exclude_last: bool = False) -> str:
        """把最近 ``limit`` 条消息格式化为上下文文本；无历史返回空串。

        Args:
            limit: 注入条数（来自机器人配置；<=0 返回空串）。
            exclude_last: 是否排除最后一条——调用方把「当前消息」单独给出时置 True，避免重复。
        """
        buffer = self._buffers.get(conversation_key)
        if not buffer or limit <= 0:
            return ""
        items = list(buffer)[-limit:]
        if exclude_last and items:
            items = items[:-1]
        return "\n".join(f"{self._speaker(m)}：{m.text}" for m in items)

    @staticmethod
    def _speaker(message: HistoryMessage) -> str:
        """说话人标签：``昵称(QQ号)``——带上 QQ 号可区分昵称相同的不同成员，避免 AI 混淆。

        昵称本身就是 QQ 号（昵称缺失时的兜底）时不重复拼接。
        """
        if not message.user_id or message.nickname == str(message.user_id):
            return message.nickname
        return f"{message.nickname}({message.user_id})"

    def clear(self, conversation_key: str | None = None) -> None:
        """清空缓冲（不传 key 清全部）"""
        if conversation_key is None:
            self._buffers.clear()
        else:
            self._buffers.pop(conversation_key, None)
