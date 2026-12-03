"""QQ 机器人核心服务：编排插件系统与 AI 聊天的生命周期、消息接入（命令路由 / @触发 AI）。

消息处理流程（消费 message 模块的统一消息）::

    收到消息（非自己发送）
      ├─ 系统级黑名单命中 → 静默忽略
      ├─ 文本以 # 开头 → 命令路由（#帮助 / 插件命令）→ 回复
      ├─ 首个词命中插件关键词 → 关键词触发（如表情名，无需 # 或 @）→ 回复
      └─ 其他文本
           ├─ 群聊：必须 @机器人 才触发 AI 聊天
           └─ 私聊：直接触发 AI 聊天
                └─ LangChain Agent（内置工具 / 插件工具）→ 回复

机器人入群（notice.group_increase / request.group.invite）
  └─ 入群审核（join_review）→ 私聊通知主人 → #同意进群 / #拒绝进群 / #待审群

职责边界：
- 本服务是框架核心（进程内单例），实现 ``BotHost`` 协议（插件经上下文回复消息）；
- 插件加载/热重载在 ``loader.py``，AI 会话在 ``ai_chat.py``；
- 入群审核在 ``join_review.py``：监听 notice/request 事件，被拉进群时私聊通知主人，
  由主人用 ``#同意进群`` / ``#拒绝进群`` / ``#待审群`` 决定去留；
- 管理接口按页面拆分子模块：插件列表 ``plugin/``、定时订阅 ``subscription/``、
  访问名单 ``access/``、机器人管理（状态/AI 配置）``bot/``；
  本层只保留框架运行必需的能力（消息接入、命令执行、AI 触发、运行时配置读取）。
"""

import base64
import json
import random
import re
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, ClassVar

from app.common.enums import RET
from app.config.setting import settings
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.modules.message.websocket.message import (
    GroupMessage,
    MessageSegment,
    NoticeMessage,
    PrivateMessage,
    RequestMessage,
    Sender,
    UnifiedMessage,
)
from app.modules.message.websocket.service import MessageWebSocketService
from app.utils.api_profiles import resolve_api_profiles
from app.utils.crypto_util import CryptoUtil

from ..access.service import AccessService
from ..bot.crud import QqBotAiConfigCRUD, QqBotPersonaCRUD
from ..plugin.crud import QqBotPluginStateCRUD
from .access_tools import AccessTools
from .ai_chat import AiChatError, QqBotAiChat
from .base import (
    AiToolContext,
    CommandContext,
    MessageSourceContext,
    PluginMeta,
    QQPlugin,
    ai_tool,
    collect_ai_tool_methods,
    get_ai_tool_context,
    reset_ai_tool_context,
    set_ai_tool_context,
)
from .constants import SYSTEM_AUTH
from .emoji_intent import is_collection_request
from .forward_input import forward_ids
from .help_image import render_help_image
from .history import ChatHistoryBuffer, summarize_segments
from .image_input import prepare_image_content
from .join_review import JoinReview
from .loader import PluginManager, resolve_plugin_dir
from .plugin_tools import PluginManageTools
from .read_tools import ConversationReadTools

# 内置帮助命令（不占用插件命令名）
_HELP_COMMANDS = ("帮助", "help")
_CLEAR_COMMANDS = ("clear", "清除")
# 帮助关键词：纯文本命中即触发帮助图（无需 # 前缀）
_HELP_KEYWORDS = ("帮助", "help", "菜单")
_FOLLOWUP_SECONDS = 60
_POKE_REPLIES = (
    "咦，谁在戳我？",
    "在呢在呢～",
    "轻一点，鲸鱼也怕痒！",
    "噗噜噜，戳出一个泡泡～",
    "被你发现啦！",
)


@dataclass
class _CommandTrace:
    conversation_key: str
    request: str
    feature: str = ""
    status: str = "处理结束"
    replies: str = ""
    active: bool = True


_command_trace: ContextVar[_CommandTrace | None] = ContextVar("qqbot_command_trace", default=None)


class _BuiltinTools(ConversationReadTools, AccessTools, PluginManageTools):
    """框架内置 AI 工具集：核心能力（帮助菜单等）不依赖插件开关，始终可供 AI 调用。

    以「内置工具宿主」形态接入插件工具体系：``ai_chat._build_tools`` 需要宿主提供
    ``meta.name`` 做工具名消歧与名单守卫。内置宿主不在插件注册表中，
    ``AccessService.check_plugin_allowed`` 对其默认放行（不受插件级名单约束）。
    """

    NAME = "__builtin__"  # 内置宿主标识（不与任何插件名冲突）

    def __init__(self, host: "QqBotService") -> None:
        self._host = host
        self.meta = PluginMeta(name=self.NAME, title="内置能力")

    @property
    def display_title(self) -> str:
        return self.meta.title

    @ai_tool(name="find_group_members", description=(
        "用户用群名片或昵称提到某人而没有 @ 或 QQ 时，查询当前群中的真实 QQ。"
        "name 填用户提到的名字，例如 B、小明；优先精确匹配群名片/昵称，其次匹配包含该名字的成员。"
        "多个候选时须向用户确认，不要擅自挑选；未找到时请用户提供 QQ 或 @，不能改用发言者。"
        "Petpet 可直接传 generate_petpet(target_name=名字)，无需先查此工具。"
    ))
    async def find_group_members(self, name: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None or not ctx.is_group or not ctx.group_id:
            return "名字查询仅支持当前群聊，请提供目标 QQ"
        try:
            matches = await self._host.find_group_members(ctx.group_id, name)
        except Exception:
            return "查询群成员失败，请稍后重试或直接 @ 目标；不要改用发言者"
        return json.dumps({"matches": matches[:10], "total": len(matches), "ambiguous": len(matches) > 1}, ensure_ascii=False)

    @ai_tool(
        name="get_project_links",
        description="查询 WhaleChan QQ Bot 的公开源码仓库（Gitee、GitHub）及部署包下载页。只返回链接，不发送消息。",
    )
    async def get_project_links(self) -> str:
        return json.dumps({
            "gitee_source": "https://gitee.com/asdnasda/whalechan-qqbot-open",
            "github_source": "https://github.com/a1442348458-design/whalechan-qqbot-open",
            "release_downloads": "https://github.com/a1442348458-design/whalechan-releases/releases",
        })

    @ai_tool(
        name="show_help",
        description=(
            "发送机器人的全局帮助菜单图片，用于用户询问机器人整体有哪些功能。"
            "用户明确询问某个插件的用法时，优先调用该插件的专用帮助工具。"
        ),
    )
    async def tool_show_help(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        # 复用框架内置帮助渲染（与 #帮助 命令同一实现）
        await self._host._send_help(ctx.message)  # noqa: SLF001
        return "已发送帮助菜单图片"


class QqBotService:
    """QQ 机器人核心服务（进程内单例）。"""

    _instance: ClassVar["QqBotService | None"] = None

    def __init__(self) -> None:
        self.plugin_dir: Path = resolve_plugin_dir()

        self.plugins = PluginManager(self.plugin_dir, host=self)
        self._builtin = _BuiltinTools(self)
        self.join_review = JoinReview(self)  # 入群审核：被拉进群后私聊通知主人，由主人决定去留
        self._history = ChatHistoryBuffer()  # 会话聊天历史（AI 记忆不含群聊闲聊，主动冒泡时靠它补上下文）
        self._command_history = ChatHistoryBuffer(capacity=20)
        self._pending_mentions: OrderedDict[tuple[int, int, int], list[tuple[float, GroupMessage]]] = OrderedDict()
        self._poke_cooldowns: OrderedDict[tuple[int, int], float] = OrderedDict()
        self.ai = QqBotAiChat(
            tool_provider=self._collect_all_tools,
            config_provider=self.get_ai_runtime_config,
            tool_guard=self._guard_ai_tool,
        )

        self._message_service: MessageWebSocketService | None = None
        self._started = False
        self._handlers_registered = False

    @classmethod
    def instance(cls) -> "QqBotService":
        """获取进程内单例（未启动时也可调用，仅提供状态/配置能力）"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ================================================= #
    # ******************* 生命周期 ********************* #
    # ================================================= #

    async def start(self) -> bool:
        """启动 QQ 机器人（幂等）：注册消息接入 + 加载全部插件。

        Returns:
            服务是否处于运行状态（配置未启用时返回 False）。
        """
        if self._started:
            return True
        if not settings.QQBOT_ENABLED:
            logger.info("QQ 机器人未启用（QQBOT_ENABLED=false），跳过启动")
            return False

        self._message_service = MessageWebSocketService.instance()
        if not self._handlers_registered:
            # 接入 message 模块的消息分发（低频注册一次；服务停用时由 _started 判断忽略）
            self._message_service.register_handler("group", self._on_message)
            self._message_service.register_handler("private", self._on_message)
            self._message_service.register_handler("notice", self._on_notice)
            self._message_service.register_handler("request", self._on_request)
            self._handlers_registered = True

        states = await self.fetch_plugin_states()
        await self.plugins.load_all(state_provider=lambda name: states.get(name))
        await AccessService.instance().refresh_cache()
        await self._ensure_default_persona()

        self._started = True
        logger.info(
            "QQ 机器人服务已启动: 插件目录={} | 插件 {} 个 | 命令 {} 个 | AI 工具 {} 个",
            self.plugin_dir,
            len(self.plugins.list_plugins()),
            self.plugins.command_count,
            len(self.plugins.collect_enabled_tools()),
        )
        return True

    async def stop(self) -> None:
        """停止 QQ 机器人：卸载全部插件（触发 on_unload）"""
        if not self._started:
            return
        for plugin in self.plugins.list_plugins():
            await self.plugins.unload_plugin(plugin.meta.name)
        self._started = False
        logger.info("QQ 机器人服务已停止")
        self._pending_mentions.clear()

    @property
    def started(self) -> bool:
        return self._started

    # ================================================= #
    # ******************* 消息接入 ********************* #
    # ================================================= #

    async def _on_message(self, message: UnifiedMessage) -> None:
        """消息入口（注册到 message 模块的分发器，串行调用）"""
        if not self._started:
            return
        if not isinstance(message, (GroupMessage, PrivateMessage)):
            return
        if message.is_self_sent:
            return  # 忽略机器人自己发出的消息
        # 系统级黑名单：命中的群/人，所有消息一律不处理（静默）
        if AccessService.instance().is_globally_blocked(group_id=getattr(message, "group_id", None), user_id=message.user_id):
            logger.debug("全局黑名单拦截: group={} user={}", getattr(message, "group_id", None), message.user_id)
            return
        # 插件消息观察（只读广播：群日报等统计类插件记录消息用；先于命令/关键词/兜底/AI，不参与接管）
        await self._notify_plugins_message(message)
        text = (message.plain_text or "").strip()
        direct_message = message
        pending_key = (message.self_id, message.group_id, message.user_id) if isinstance(message, GroupMessage) else None
        bare_mention = isinstance(message, GroupMessage) and self._is_at_bot(message) and not text and all(
            seg.type == "text" or (seg.type == "at" and str(seg.data.get("qq")) == str(message.self_id)) for seg in message.message
        )
        if bare_mention:
            message, text = self._resolve_followup_mention(message)
        elif pending_key and self._is_at_bot(message):
            pending_forward = any(forward_ids(previous.message) for _, previous in self._pending_mentions.get(pending_key, []))
            if (pending_forward and re.search(r"聊天记录|合并转发|刚发的记录", text)
                    and not forward_ids(message.message) and not self._has_reply_segment(message)):
                message, text = self._resolve_followup_mention(message)
            else:
                self._pending_mentions.pop(pending_key, None)
        if not text and not any(seg.type in {"image", "face"} for seg in message.message) and not forward_ids(message.message):
            return
        if pending_key and not self._is_at_bot(message):
            self._remember_followup_message(message)

        # 记录到会话历史缓冲：AI 的 LangGraph 记忆只含「与 AI 的对话」，主动冒泡时靠这里补群聊背景
        conversation_key = f"group:{message.group_id}" if isinstance(message, GroupMessage) else f"private:{message.user_id}"
        self._history.append(
            conversation_key,
            nickname=self._sender_nickname(message),
            user_id=message.user_id,
            text=text or ("[合并转发聊天记录]" if forward_ids(message.message) else "[图片]"),
        )

        if text.startswith("#"):
            self._pending_mentions.pop(pending_key, None)
            await self._handle_command(message, text)
            return
        if text in _HELP_KEYWORDS:
            self._pending_mentions.pop(pending_key, None)
            async with self._capture_command(message, text):
                await self._send_help(message)
            return
        if is_collection_request(direct_message):
            self._pending_mentions.pop(pending_key, None)
            await self._handle_emoji_collection(direct_message)
            return
        if await self._handle_keyword(message, text):
            self._pending_mentions.pop(pending_key, None)
            return  # 关键词命中（如表情名）：已处理，不再走 AI
        if await self._handle_plugin_fallback(message, text):
            self._pending_mentions.pop(pending_key, None)
            return  # 插件消息兜底已接管（如 AI 概率自动回复）
        await self._handle_ai_chat(message, text, direct_message=direct_message)

    async def _on_notice(self, message: UnifiedMessage) -> None:
        """通知事件入口：机器人入群审核、群成员欢迎及离群通知。"""
        if not self._started or not isinstance(message, NoticeMessage):
            return
        if message.notice_type == "notify" and message.sub_type == "poke":
            await self._handle_poke(message)
            return
        await self.join_review.handle_notice(message)
        if message.notice_type not in {"group_increase", "group_decrease"}:
            return
        if message.group_id <= 0 or message.user_id <= 0 or message.user_id == message.self_id:
            return
        if AccessService.instance().is_globally_blocked(group_id=message.group_id, user_id=message.user_id):
            return
        if message.notice_type == "group_increase":
            segments = [
                {"type": "at", "data": {"qq": str(message.user_id)}},
                {"type": "text", "data": {"text": " 欢迎加入本群～很高兴认识你！"}},
            ]
            emoji = "happy"
        else:
            # 成员已离群，使用陌生人信息接口；查询失败时仍以 QQ 号通知。
            try:
                nickname = await self.get_stranger_nickname(message.user_id)
            except Exception:
                logger.warning("离群成员昵称查询失败: group={} user={}", message.group_id, message.user_id)
                nickname = ""
            member = f"{nickname}（{message.user_id}）" if nickname else str(message.user_id)
            segments = [{"type": "text", "data": {"text": f"{member}不跟我们玩了。"}}]
            emoji = "cry"
        image_path = resolve_plugin_dir() / "ai_emoji" / "assets" / "whale_chan_v1" / f"whale_v1_{emoji}.png"
        try:
            image_data = base64.b64encode(image_path.read_bytes()).decode()
            segments.append({"type": "image", "data": {"file": f"base64://{image_data}"}})
        except OSError:
            logger.warning("群成员通知表情包读取失败: {}", image_path)
        await self.send_segments(segments, group_id=message.group_id)

    async def _handle_poke(self, message: NoticeMessage) -> None:
        """从预设语句池回复戳一戳，按会话及发送者限频。"""
        if message.self_id <= 0 or message.target_id != message.self_id or message.user_id <= 0 or message.user_id == message.self_id:
            return
        group_id = message.group_id if message.group_id > 0 else None
        if AccessService.instance().is_globally_blocked(group_id=group_id, user_id=message.user_id):
            return
        key = (group_id or 0, message.user_id)
        now = time.monotonic()
        if now - self._poke_cooldowns.get(key, float("-inf")) < 10:
            return
        self._poke_cooldowns[key] = now
        self._poke_cooldowns.move_to_end(key)
        while len(self._poke_cooldowns) > 1024:
            self._poke_cooldowns.popitem(last=False)
        try:
            await self.send_text(random.choice(_POKE_REPLIES), group_id=group_id, user_id=None if group_id else message.user_id)
        except Exception as exc:
            logger.warning("处理戳一戳失败: group={} user={} | {}", group_id, message.user_id, exc)

    async def _on_request(self, message: UnifiedMessage) -> None:
        """请求事件入口：群邀请（机器人尚未入群）交由主人同意 / 拒绝。"""
        if not self._started or not isinstance(message, RequestMessage):
            return
        await self.join_review.handle_request(message)

    def _remember_followup_message(self, message: GroupMessage) -> None:
        """暂存同一群友近期未被接管的内容；仅保留有界消息段，不持有原始消息对象。"""
        key = (message.self_id, message.group_id, message.user_id)
        now = time.monotonic()
        segments = [MessageSegment(seg.type, dict(seg.data)) for seg in message.message if seg.type in {"text", "image", "face", "at", "forward", "json"}]
        if len(segments) > 24 or len(json.dumps([seg.to_dict() for seg in segments], ensure_ascii=False)) > 65536:
            self._pending_mentions.pop(key, None)
            return
        recent = [(stamp, previous) for stamp, previous in self._pending_mentions.pop(key, []) if now - stamp <= _FOLLOWUP_SECONDS]
        if not any(previous.message_id == message.message_id and message.message_id for _, previous in recent):
            recent.append((now, replace(message, message=segments, raw_message="")))
        self._pending_mentions[key] = recent[-3:]
        while len(self._pending_mentions) > 200:
            self._pending_mentions.popitem(last=False)

    def _resolve_followup_mention(self, message: GroupMessage) -> tuple[GroupMessage, str]:
        """纯 @ 只消费同群同用户近期未处理的消息，保留本次 @ 的消息 ID 用于回复。"""
        key = (message.self_id, message.group_id, message.user_id)
        now = time.monotonic()
        recent = [previous for stamp, previous in self._pending_mentions.pop(key, []) if
                  now - stamp <= _FOLLOWUP_SECONDS and
                  (not message.time or not previous.time or 0 <= message.time - previous.time <= _FOLLOWUP_SECONDS)]
        if not recent:
            return message, "你在吗？"
        segments, texts = [], []
        for previous in recent:
            segments.extend(previous.message)
            body = previous.plain_text.strip()
            if any(seg.type == "face" for seg in previous.message):
                body += " " + " ".join(f"[QQ表情 {seg.data.get('id', '')}]" for seg in previous.message if seg.type == "face")
            if body.strip():
                texts.append(body.strip())
        segments.extend(message.message)
        if message.plain_text.strip():
            texts.append(message.plain_text.strip())
        logger.debug("关联补发 @ 消息: group={} user={} source_ids={}", message.group_id, message.user_id, [row.message_id for row in recent])
        return replace(message, message=segments), "\n".join(texts) or ("请查看我刚发的合并转发聊天记录。" if forward_ids(segments) else "请看看我刚发的图片。")

    async def _notify_plugins_message(self, message: GroupMessage | PrivateMessage) -> None:
        """插件消息观察：把每条消息广播给覆写了 ``on_message`` 的插件（只读，不参与接管）。

        与命令 / 关键词 / 兜底一致，先在框架层完成插件级黑/白名单校验；
        单个插件异常被隔离（记日志后继续），不影响消息主流程与其他插件。
        """
        access = AccessService.instance()
        for plugin in self.plugins.list_plugins():
            if not plugin.enabled:
                continue
            instance = plugin.instance
            if type(instance).on_message is QQPlugin.on_message:
                continue  # 未覆写观察钩子：跳过（每条消息都会走到这里，省一次无谓调用）
            if not access.check_plugin_allowed(plugin.meta.name, group_id=getattr(message, "group_id", None), user_id=message.user_id):
                continue
            try:
                await instance.on_message(MessageSourceContext(host=self, message=message))
            except Exception as e:
                logger.exception("插件消息观察失败: {} | {}", plugin.meta.name, e)

    # ── 命令路由 ──

    @staticmethod
    def _parse_command(text: str) -> tuple[str, list[str], str] | None:
        """解析 ``#命令 参数1 参数2``：返回 (命令名, 参数列表, 原始参数字符串)"""
        if not text.startswith("#"):
            return None
        body = text[1:].strip()
        if not body:
            return None
        parts = body.split()
        command = parts[0]
        return command, parts[1:], body[len(command) :].strip()

    async def _handle_command(self, message: GroupMessage | PrivateMessage, text: str) -> None:
        parsed = self._parse_command(text)
        if parsed and parsed[0] in _CLEAR_COMMANDS:
            if not isinstance(message, GroupMessage):
                await self._reply(message, "请在需要清除 agent 聊天记忆的群中使用 #clear 或 #清除")
                return
            if parsed[1]:
                await self._reply(message, "用法：#clear 或 #清除，仅清除当前群的 agent 聊天记忆")
                return
            key = f"group:{message.group_id}"
            self.ai.clear_conversation(key)
            self._history.clear(key)
            self._command_history.clear(key)
            for pending in list(self._pending_mentions):
                if pending[1] == message.group_id:
                    self._pending_mentions.pop(pending, None)
            # 清除命令不进入命令记录，避免下一轮又被注入上下文。
            await self._reply(message, "已清除本群的 agent 聊天记忆，接下来将开始新的对话。")
            return
        async with self._capture_command(message, text):
            await self._dispatch_command(message, text)

    async def _dispatch_command(self, message: GroupMessage | PrivateMessage, text: str) -> None:
        parsed = self._parse_command(text)
        if parsed is None:
            return
        command, args, args_text = parsed

        if command in _HELP_COMMANDS:
            await self._send_help(message)
            return

        # 内置入群审核命令（仅主人可用）：先于插件命令解析，避免与插件同名命令冲突
        review_reply = await self.join_review.try_handle_command(message, command, args_text)
        if review_reply is not None:
            if review_reply.strip():
                await self._reply(message, review_reply)
            return

        found = self.plugins.find_command(command)
        if found is None:
            await self._reply(message, f"未找到命令 #{command}，输入 #帮助 查看可用命令")
            return

        plugin, handler = found
        # 插件级黑/白名单：未对当前群/人开放时静默忽略（拉黑语义：不响应）
        access = AccessService.instance()
        if not access.check_plugin_allowed(plugin.meta.name, group_id=getattr(message, "group_id", None), user_id=message.user_id):
            logger.debug("命令被插件名单拦截: #{} | 插件={} | 来源群={} 用户={}", command, plugin.meta.name, getattr(message, "group_id", None), message.user_id)
            return
        ctx = CommandContext(
            host=self,
            message=message,
            command=command,
            args=args,
            args_text=args_text,
            plugin_name=plugin.meta.name,
        )
        trace = _command_trace.get()
        if trace:
            trace.feature = plugin.meta.name
        try:
            result = await handler(ctx)
        except Exception as e:
            if trace:
                trace.status = "执行异常"
            logger.exception("命令执行失败: #{} | 插件={} | {}", command, plugin.meta.name, e)
            await self._reply(message, f"命令 #{command} 执行出错，请稍后再试")
            return
        # 返回字符串则自动回复；返回 None 表示插件已自行回复
        if isinstance(result, str) and result.strip():
            await ctx.reply(result)

    async def _handle_keyword(self, message: GroupMessage | PrivateMessage, text: str) -> bool:
        async with self._capture_command(message, text):
            return await self._dispatch_keyword(message, text)

    async def _dispatch_keyword(self, message: GroupMessage | PrivateMessage, text: str) -> bool:
        """关键词触发：消息首个词命中插件关键词即触发（无需 ``#`` 前缀、也无需 @机器人）。

        Returns:
            True 表示已命中并处理（调用方不应再走 AI 聊天）；False 表示未命中。
        """
        parts = text.split()
        if not parts:
            return False
        word = parts[0]
        found = self.plugins.find_keyword(word)
        if found is None:
            return False
        plugin, keyword = found
        args_text = text[len(keyword) :].strip()

        # 插件级黑/白名单：未对当前群/人开放时静默忽略（与命令语义一致）
        access = AccessService.instance()
        if not access.check_plugin_allowed(plugin.meta.name, group_id=getattr(message, "group_id", None), user_id=message.user_id):
            logger.debug("关键词被插件名单拦截: 「{}」| 插件={} | 群={} 用户={}", word, plugin.meta.name, getattr(message, "group_id", None), message.user_id)
            return True

        ctx = CommandContext(
            host=self,
            message=message,
            command=keyword,
            args=args_text.split(),
            args_text=args_text,
            plugin_name=plugin.meta.name,
        )
        trace = _command_trace.get()
        if trace:
            trace.feature = plugin.meta.name
        try:
            result = await plugin.instance.on_keyword(ctx)
        except Exception as e:
            if trace:
                trace.status = "执行异常"
            logger.exception("关键词触发失败: 「{}」| 插件={} | {}", word, plugin.meta.name, e)
            await self._reply(message, f"处理「{word}」时出错，请稍后再试")
            return True
        if isinstance(result, str) and result.strip():
            await ctx.reply(result)
        return True

    @asynccontextmanager
    async def _capture_command(self, message: GroupMessage | PrivateMessage, text: str):
        key = f"group:{message.group_id}" if isinstance(message, GroupMessage) else f"private:{message.user_id}"
        mentions = [str(seg.data.get("qq", "")) for seg in message.message if seg.type == "at"]
        trace = _CommandTrace(key, (text + (f"；@QQ：{', '.join(mentions)}" if mentions else ""))[:1000])
        token = _command_trace.set(trace)
        try:
            yield
        except BaseException:
            trace.status = "执行中断或发送失败"
            raise
        finally:
            trace.active = False
            _command_trace.reset(token)
            if trace.feature or trace.replies:
                self._command_history.append(
                    key, nickname=self._sender_nickname(message), user_id=message.user_id,
                    text=f"功能：{trace.feature or '内置命令/命令请求'}；请求：{trace.request}；"
                         f"状态：{trace.status}；机器人回复：{trace.replies or '未产生可记录回复，不能据此推断业务成功'}",
                )

    @staticmethod
    def _capture_command_reply(text: str, *, group_id: int | None, user_id: int | None) -> None:
        trace = _command_trace.get()
        key = f"group:{group_id}" if group_id is not None else f"private:{user_id}"
        if trace is not None and trace.active and trace.conversation_key == key:
            # 保留最近的回复，防止较长的「开始处理」回执挤掉最终结果。
            trace.replies = (trace.replies + text[:2000] + "\n")[-2000:]

    async def _send_help(self, message: GroupMessage | PrivateMessage) -> None:
        """帮助：把插件命令清单渲染为图片并发送到来源会话。"""
        sections: list[tuple[str, str, list[tuple[str, str]]]] = [
            ("聊天记忆", "清除当前群的 agent 对话记忆", [("clear / #清除", "清空本群记忆，开始新对话")]),
        ]
        for plugin in sorted(self.plugins.list_plugins(), key=lambda plugin: plugin.meta.help_priority, reverse=True):
            if not plugin.enabled:
                continue
            if not plugin.meta.show_in_help:
                continue  # 管理类/敏感功能（如伪造聊天记录）不进帮助图
            cmds = [(cmd_name, spec.help or "") for cmd_name, spec in plugin.command_specs.items()]
            if cmds:
                sections.append((plugin.display_title, plugin.meta.help_text or plugin.meta.description or "", cmds))

        png = render_help_image(sections, title="帮助菜单", subtitle="发 #命令、关键词，或 @机器人 直接说要干什么")
        b64 = base64.b64encode(png).decode()
        segment = [{"type": "image", "data": {"file": f"base64://{b64}"}}]
        if isinstance(message, GroupMessage):
            await self.send_segments(segment, group_id=message.group_id)
        else:
            await self.send_segments(segment, user_id=message.user_id)

    # ── AI 聊天 ──

    def _is_at_bot(self, message: GroupMessage) -> bool:
        """群聊消息是否 @ 了机器人"""
        self_id = str(message.self_id or "")
        if not self_id:
            return False
        return any(seg.type == "at" and str(seg.data.get("qq", "")) == self_id for seg in message.message)

    async def _handle_emoji_collection(self, message: GroupMessage | PrivateMessage) -> None:
        """明确收藏由框架绑定当前消息并走收集工具，不交给模型随机选图。"""
        plugin = self.plugins.get("ai_emoji_collect")
        tool = plugin.tools.get("collect_emoji") if plugin and plugin.enabled and plugin.as_tool else None
        if tool is None:
            await self._reply(message, "当前未开启表情包收藏，未保存也没有发送其他表情。")
            return
        ctx = AiToolContext(host=self, message=message)
        token = set_ai_tool_context(ctx)
        try:
            reason = await self._guard_ai_tool("ai_emoji_collect")
            if reason:
                await self._reply(message, reason)
                return
            config = await self.get_ai_runtime_config()
            if not config or not config.get("enabled") or not config.get("tools_enabled", True):
                await self._reply(message, "当前 AI 或工具调用未启用，未收藏这张表情。")
                return
            _, collect = tool
            result = await collect()
        except Exception as exc:
            logger.warning("表情收藏工具执行失败: message_id={} error={}", message.message_id, type(exc).__name__)
            result = "未能完成这次收藏，请稍后重试。"
        finally:
            reset_ai_tool_context(token)
        await self._reply(message, result)

    async def _handle_ai_chat(
        self, message: GroupMessage | PrivateMessage, text: str, *, direct_message: GroupMessage | PrivateMessage | None = None,
    ) -> None:
        """AI 聊天触发：@机器人 / 私聊。

        触发规则（概率自动回复已抽离为 ``ai_auto_reply`` 插件，经消息兜底钩子接管）：
        - 群聊：@机器人 → 必触发；
        - 私聊：直接触发。
        """
        config = await self.get_ai_runtime_config()
        if not config or not config.get("enabled"):
            return  # AI 聊天未启用：静默（可用 #命令 交互）

        if isinstance(message, GroupMessage) and not self._is_at_bot(message):
            return

        await self._do_ai_chat(message, text, config=config, direct_message=direct_message)

    async def _handle_plugin_fallback(self, message: GroupMessage | PrivateMessage, text: str) -> bool:
        """插件消息兜底：让启用插件接管「群聊普通消息（非 @）」。

        私聊仅调用声明 accepts_private=True 的插件，未接管时照常交给 AI；插件级黑/白名单
        在此统一校验（与命令、关键词触发语义一致）。任一插件返回 True 即停止后续 AI。

        声明 ``accepts_at_mention=True`` 的插件可以接管 @机器人 的明确请求。
        ``accepts_at_reply=True`` 仅放行同时包含 @机器人 和引用段的消息（如 TRPG 跑团）。
        插件未接管时，消息继续交给 AI 对话。
        """
        private = isinstance(message, PrivateMessage)
        at_bot = not private and self._is_at_bot(message)
        # 回复机器人消息时客户端会自动 @ 机器人：@ 且含 reply 段，才给「声明例外」的插件机会
        at_reply = at_bot and self._has_reply_segment(message)
        access = AccessService.instance()
        group_id = None if private else message.group_id
        conversation_key = f"private:{message.user_id}" if private else f"group:{group_id}"
        for plugin in self.plugins.list_plugins():
            if not plugin.enabled:
                continue
            if private and not getattr(plugin.instance, "accepts_private", False):
                continue
            if at_bot and not (getattr(plugin.instance, "accepts_at_mention", False) or (at_reply and getattr(plugin.instance, "accepts_at_reply", False))):
                continue
            if not access.check_plugin_allowed(plugin.meta.name, group_id=group_id, user_id=message.user_id):
                continue
            ctx = AiToolContext(host=self, message=message, conversation_key=conversation_key)
            token = set_ai_tool_context(ctx)
            try:
                handled = await plugin.instance.on_fallback(ctx)
            except Exception as e:
                logger.exception("插件消息兜底失败: {} | {}", plugin.meta.name, e)
                continue
            finally:
                reset_ai_tool_context(token)
            if handled:
                return True
        return False

    @staticmethod
    def _has_reply_segment(message: GroupMessage) -> bool:
        """消息是否引用了某条消息（OneBot ``reply`` 段）。"""
        return any(seg.type == "reply" for seg in (message.message or []))

    async def trigger_ai_reply(self, message: GroupMessage | PrivateMessage, text: str) -> bool:
        """触发一次 AI 聊天并回复到来源会话（供插件消息兜底钩子调用）。

        Returns:
            True 表示已接管该消息（AI 已启用并尝试回复）；AI 未启用返回 False。
        """
        config = await self.get_ai_runtime_config()
        if not config or not config.get("enabled"):
            return False
        await self._do_ai_chat(message, text, config=config)
        return True

    async def _do_ai_chat(
        self, message: GroupMessage | PrivateMessage, text: str, *,
        config: dict[str, Any] | None = None, direct_message: GroupMessage | PrivateMessage | None = None,
    ) -> str | None:
        """执行 AI 对话并回复到来源会话（注入聊天背景 + 设置 / 重置 AI 工具上下文）。"""
        conversation_key = f"group:{message.group_id}" if isinstance(message, GroupMessage) else f"private:{message.user_id}"
        if config is None:
            config = await self.get_ai_runtime_config()
        speaker = self._sender_label(message)
        owner_qq = int((config or {}).get("owner_qq") or 0)
        if owner_qq > 0:
            speaker += "【机器人主人】" if message.user_id == owner_qq else "【普通用户】"
        records = forward_ids(message.message)
        prompt_text = self._compose_prompt(conversation_key, text or ("请查看这条合并转发聊天记录。" if records else "请看看这张图片。"), config, speaker=speaker)
        if records:
            prompt_text += f"\n【当前消息附件】包含 {len(records)} 条合并转发聊天记录；请调用 get_quoted_forward 读取真实内容，不要声称无法读取或猜测内容。"
        bot_qq = int(message.self_id or 0)
        targets = list(dict.fromkeys(int(seg.data["qq"]) for seg in message.message if seg.type == "at" and str(seg.data.get("qq", "")).isdigit() and int(seg.data["qq"]) > 0 and int(seg.data["qq"]) != bot_qq))
        prompt_text = (
            f"【当前消息头像身份（系统提取）】发言者 QQ={message.user_id}；机器人 QQ={bot_qq}；"
            f"被@的其他群友 QQ={targets}。Petpet 目标 qq=0 时自动选择 {'首个被@群友' if targets else '发言者'}；"
            "若正文用名字指定他人，则传 target_name 按群名片/昵称查询，不能采用以上默认目标。"
            "from_qq=0 表示机器人发起，机器人 QQ 不要填入目标 qq。\n" + prompt_text
        )
        image_content = await prepare_image_content(message.message)
        content = [{"type": "text", "text": prompt_text}, *image_content] if image_content else prompt_text
        # 写入 AI 工具上下文：插件工具（@ai_tool）内可通过 get_ai_tool_context() 获知来源会话与用户
        tool_context = AiToolContext(host=self, message=message, conversation_key=conversation_key, direct_message=direct_message)
        token = set_ai_tool_context(tool_context)
        try:
            try:
                answer = await self.ai.chat(content, conversation_key=conversation_key)
            finally:
                reset_ai_tool_context(token)
        except AiChatError as e:
            logger.warning("AI 对话失败: session={} | {}", conversation_key, e)
            if tool_context.sent_media:
                logger.info("本轮工具已向来源会话发送媒体结果，跳过后续模型失败提示: {}", conversation_key)
                return None
            await self._reply(message, "AI 服务暂不可用，请稍后再试")
            return None
        if answer:
            await self._reply(message, answer)
        return answer

    def _compose_prompt(self, conversation_key: str, text: str, config: dict[str, Any] | None, *, speaker: str) -> str:
        """给用户输入拼接「最近聊天记录」（条数由机器人配置 context_message_count 决定）。

        AI 的记忆只含与它的对话；主动冒泡 / 接话时需要群聊背景，否则容易答非所问。
        群聊里每条消息都带「昵称(QQ号)」说话人标签，避免 AI 把不同成员当成同一个人。
        当前消息不重复出现在背景里（exclude_last）；无历史时只标注当前说话人。
        """
        current = f"{speaker}：{text}"
        commands = self._command_history.format_recent(conversation_key, limit=10)
        if commands:
            current = (
                "【近期功能调用及实际回复（供回顾结果和补全参数；以当前消息决定是否调用工具。"
                "当前用户再次请求同一功能时，按本轮新请求处理；仅询问上次结果时，参考历史回复。"
                "处理结束不代表业务成功，图片内容未解析时不要臆测）】\n"
                f"{commands}\n【当前消息】\n{current}"
            )
        limit = int((config or {}).get("context_message_count") or 0)
        if limit <= 0:
            return current
        history = self._history.format_recent(conversation_key, limit=limit, exclude_last=True)
        if not history:
            return current
        return (
            "【最近的聊天记录（供你了解上下文，不必逐条回应；每行格式为「昵称(QQ号)：内容」，"
            "可能有多人交替发言，请注意区分不同的人）】\n"
            f"{history}\n"
            "【以上是背景信息，现在回复下面这条消息】\n"
            f"{current}"
        )

    @staticmethod
    def _sender_nickname(message: GroupMessage | PrivateMessage) -> str:
        """取消息发送者昵称（缺失时退化为 QQ 号）"""
        sender = getattr(message, "sender", None)
        return getattr(sender, "nickname", "") or str(message.user_id)

    @staticmethod
    def _sender_label(message: GroupMessage | PrivateMessage) -> str:
        """说话人标签「昵称(QQ号)」：让 AI 知道当前这条消息是谁发的（昵称缺失时只用 QQ 号）。"""
        sender = getattr(message, "sender", None)
        nickname = getattr(sender, "nickname", "") or getattr(sender, "card", "") or ""
        return f"{nickname}({message.user_id})" if nickname else str(message.user_id)

    async def _reply(self, message: GroupMessage | PrivateMessage, text: str) -> None:
        """回复到消息来源会话（群聊回群、私聊回人）"""
        if isinstance(message, GroupMessage):
            await self.send_text(text, group_id=message.group_id)
        else:
            await self.send_text(text, user_id=message.user_id)

    # ================================================= #
    # ******************* BotHost 实现 ***************** #
    # ================================================= #

    async def send_text(self, text: str, *, group_id: int | None = None, user_id: int | None = None, reply_to: int | None = None) -> Any:
        """发送文本消息（插件上下文与 AI 回复共用）"""
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        result = await self._message_service.send_text(text, group_id=group_id, user_id=user_id, reply_to=reply_to)
        self._capture_command_reply(text, group_id=group_id, user_id=user_id)
        return result

    async def send_segments(self, segments: list[dict[str, Any]], *, group_id: int | None = None, user_id: int | None = None) -> Any:
        """发送消息段数组（图文混排等）"""
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        result = await self._message_service.send_segments(segments, group_id=group_id, user_id=user_id)
        if any(segment.get("type") in {"image", "video", "record", "file"} for segment in segments):
            self._record_ai_media_delivery(group_id=group_id, user_id=user_id)
        self._capture_command_reply(summarize_segments(segments), group_id=group_id, user_id=user_id)
        return result

    async def upload_group_file(self, group_id: int, file: str, name: str) -> Any:
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        result = await self._message_service.upload_group_file(group_id, file, name)
        self._record_ai_media_delivery(group_id=group_id, user_id=None)
        self._capture_command_reply(f"[文件] {name}", group_id=group_id, user_id=None)
        return result

    async def upload_private_file(self, user_id: int, file: str, name: str) -> Any:
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        result = await self._message_service.upload_private_file(user_id, file, name)
        self._record_ai_media_delivery(group_id=None, user_id=user_id)
        self._capture_command_reply(f"[文件] {name}", group_id=None, user_id=user_id)
        return result

    def _record_ai_media_delivery(self, *, group_id: int | None, user_id: int | None) -> None:
        ctx = get_ai_tool_context()
        if ctx is None or ctx.host is not self:
            return
        if (ctx.is_group and group_id == ctx.group_id) or (not ctx.is_group and group_id is None and user_id == ctx.user_id):
            ctx.sent_media = True

    async def send_forward(self, nodes: list[dict[str, Any]], *, group_id: int | None = None, user_id: int | None = None, timeout: float | None = None) -> Any:
        """发送合并转发消息（聊天记录形式）"""
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        options = {"timeout": timeout} if timeout is not None else {}
        result = await self._message_service.send_forward(nodes, group_id=group_id, user_id=user_id, **options)
        summaries = []
        for node in nodes[:5]:
            content = (node.get("data") if node.get("type") == "node" else node) or {}
            segments = content.get("content", [])
            summaries.append(summarize_segments(segments) if isinstance(segments, list) else str(segments)[:2000])
        self._capture_command_reply("[合并转发聊天记录]" + "\n".join(summaries), group_id=group_id, user_id=user_id)
        return result

    async def get_group_member_nickname(self, group_id: int, user_id: int) -> str:
        """查询群成员昵称；查不到返回空字符串。"""
        if self._message_service is None:
            return ""
        info = await self._message_service.get_group_member_info(group_id, user_id)
        if info:
            return str(info.get("nickname") or info.get("card") or "")
        return ""

    async def get_group_info(self, group_id: int) -> dict[str, Any] | None:
        """查询群信息（群名等）；服务未就绪或查询失败返回 None。"""
        if self._message_service is None:
            return None
        return await self._message_service.get_group_info(group_id)

    async def get_stranger_nickname(self, user_id: int) -> str:
        """查询陌生人昵称（群邀请场景机器人尚未入群，无法查群成员）；失败返回空串。"""
        if self._message_service is None:
            return ""
        info = await self._message_service.get_stranger_info(user_id)
        return str((info or {}).get("nickname") or "")

    async def set_group_add_request(self, flag: str, *, sub_type: str = "invite", approve: bool = True) -> None:
        """同意 / 拒绝群邀请（flag 来自入群 request 事件）。"""
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        await self._message_service.set_group_add_request(flag, sub_type=sub_type, approve=approve)

    async def leave_group(self, group_id: int) -> None:
        """退出群聊（入群审核拒绝时使用）。"""
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        await self._message_service.set_group_leave(group_id)

    async def read_conversation_data(self, action: str, params: dict[str, Any]) -> Any:
        """内置只读工具的数据入口，消息层负责校验动作白名单及响应。"""
        if self._message_service is None:
            raise ValueError("消息服务尚未连接，请稍后重试")
        return await self._message_service.read_qq_data(action, params)

    async def perform_conversation_action(self, action: str, params: dict[str, Any]) -> Any:
        if self._message_service is None:
            raise ValueError("消息服务尚未连接，请稍后重试")
        return await self._message_service.perform_qq_action(action, params)

    async def find_group_members(self, group_id: int, name: str) -> list[dict[str, Any]]:
        """群名片和昵称精确优先；短名字只做精确匹配，避免单字误命中。"""
        def normalize(value: str) -> str:
            return "".join(unicodedata.normalize("NFKC", value).casefold().split())

        query = normalize(name.strip().strip('「」『』“”\"\''))
        if not query:
            return []
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪，无法查询群成员", code=RET.SERVICE_UNAVAILABLE.code)
        members = await self._message_service.get_group_member_list(group_id)
        exact, partial = {}, {}
        for member in members:
            qq = str(member.get("user_id", ""))
            if not qq.isdigit() or int(qq) <= 0:
                continue
            row = {"user_id": int(qq), "nickname": str(member.get("nickname") or ""), "card": str(member.get("card") or "")}
            names = [normalize(row["nickname"]), normalize(row["card"])]
            if query in names:
                exact[row["user_id"]] = row
            elif len(query) >= 2 and any(query in candidate for candidate in names if candidate):
                partial[row["user_id"]] = row
        return list((exact or partial).values())

    async def fetch_group_msg_history(
        self,
        group_id: int,
        *,
        count: int = 1000,
        message_seq: int | None = None,
        reverse_order: bool = False,
    ) -> list[dict[str, Any]]:
        """拉取群历史消息（NapCat 扩展接口；供群日报等统计插件回溯历史）。

        不传 ``message_seq`` 取最新 count 条；``message_seq`` + ``reverse_order=True``
        向前（更早）翻页。失败抛 :class:`CustomException`，由调用方兜底。
        """
        if self._message_service is None:
            raise CustomException(msg="消息服务未就绪", code=RET.SERVICE_UNAVAILABLE.code)
        return await self._message_service.get_group_msg_history(
            group_id,
            count=count,
            message_seq=message_seq,
            reverse_order=reverse_order,
        )

    async def get_group_list(self) -> list[dict[str, Any]]:
        """拉取机器人加入的全部群（供订阅自动配置等场景使用）；服务未就绪返回空列表。"""
        if self._message_service is None:
            return []
        return await self._message_service.get_group_list()

    # ================================================= #
    # ******************* 命令执行能力 ***************** #
    # ================================================= #

    async def execute_command(self, command: str, args_text: str = "", *, message: GroupMessage | PrivateMessage) -> str | None:
        """执行指定命令并返回文本结果（不自动发送；供定时订阅等场景复用命令体系）。

        Raises:
            CustomException: 命令不存在或所属插件未启用。
        """
        found = self.plugins.find_command(command)
        if found is None:
            raise CustomException(msg=f"命令不存在或所属插件未启用: #{command}", code=RET.NOT_FOUND.code)
        plugin, handler = found
        # 插件级黑/白名单同样约束订阅等程序化调用
        if not AccessService.instance().check_plugin_allowed(plugin.meta.name, group_id=getattr(message, "group_id", None), user_id=getattr(message, "user_id", None)):
            raise CustomException(msg=f"该命令未对目标会话开放: #{command}", code=RET.FORBIDDEN.code)
        args = args_text.split() if args_text else []
        ctx = CommandContext(
            host=self,
            message=message,
            command=command,
            args=args,
            args_text=args_text,
            plugin_name=plugin.meta.name,
        )
        result = await handler(ctx)
        return result if isinstance(result, str) else None

    def build_virtual_message(self, *, user_id: int, nickname: str, text: str, target_type: str, target_id: int) -> GroupMessage | PrivateMessage:
        """构造「虚拟消息」（定时订阅等无真实消息来源的场景使用）"""
        self_id = 0
        if self._message_service is not None:
            self_id = int(self._message_service.status.get("self_id") or 0)
        now_ts = int(datetime.now().timestamp())
        segments = [MessageSegment(type="text", data={"text": text})]
        sender = Sender(user_id=user_id, nickname=nickname)
        if target_type == "group":
            return GroupMessage(
                message_id=0,
                time=now_ts,
                user_id=user_id,
                self_id=self_id,
                raw_message=text,
                message=segments,
                sender=sender,
                group_id=target_id,
                group_name="",
            )
        return PrivateMessage(
            message_id=0,
            time=now_ts,
            user_id=user_id,
            self_id=self_id,
            raw_message=text,
            message=segments,
            sender=sender,
            target_id=target_id,
        )

    # ================================================= #
    # ******************* 运行时支撑 ******************* #
    # ================================================= #

    def _collect_all_tools(self) -> list[tuple[Any, str, Callable, Any]]:
        """收集全部 AI 可用工具：插件工具（受开关/「作为工具」过滤）+ 框架内置工具（始终可用）。

        供 ``QqBotAiChat`` 的 tool_provider 使用；返回 ``[(宿主, 工具名, 方法, 声明), ...]``，
        宿主提供 ``meta.name`` 供工具名消歧与名单守卫。
        """
        # 内置工具先注册；同名插件工具由 Agent 包装层添加插件名前缀。
        tools = [
            (self._builtin, tool_name, method, spec)
            for tool_name, (spec, method) in collect_ai_tool_methods(self._builtin).items()
        ]
        tools.extend(self.plugins.collect_enabled_tools())
        return tools

    async def fetch_plugin_states(self) -> dict[str, tuple[bool, bool]]:
        """批量读取插件持久化状态：name -> (enabled, as_tool)（插件管理子模块亦复用）"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPluginStateCRUD(SYSTEM_AUTH, session)
            rows = await crud.get_list(order_by=[{"id": "asc"}])
        return {row.plugin_name: (row.enabled, row.as_tool) for row in rows}

    @staticmethod
    async def _ensure_default_persona() -> None:
        """确保至少有一条人格：人格表为空时插入默认「大肥鱼」人格并设为启用。"""
        async with async_db_session() as session, session.begin():
            crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            if await crud.count() > 0:
                return
            from .ai_chat import DEFAULT_SYSTEM_PROMPT

            await crud.create(data={"name": "大肥鱼", "prompt": DEFAULT_SYSTEM_PROMPT, "is_active": True})
            logger.info("已初始化默认 AI 人格：大肥鱼")

    async def _guard_ai_tool(self, plugin_name: str) -> str | None:
        """AI 工具守卫：工具执行前判定当前会话是否可用该插件（返回拦截原因或 None）"""
        ctx = get_ai_tool_context()
        if ctx is None:
            return None
        if not AccessService.instance().check_plugin_allowed(plugin_name, group_id=ctx.group_id, user_id=ctx.user_id):
            return "该功能未对当前会话开放"
        return None

    async def get_ai_runtime_config(self) -> dict[str, Any] | None:
        """读取 AI 运行时配置（api_key 已解密为明文；供 AI 引擎与状态查询使用）。

        优先级：数据库配置 > 环境配置（OPENAI_*）。两者都没有则返回 None。
        """
        async with async_db_session() as session, session.begin():
            crud = QqBotAiConfigCRUD(SYSTEM_AUTH, session)
            record = await crud.get_config()
            persona_crud = QqBotPersonaCRUD(SYSTEM_AUTH, session)
            persona = await persona_crud.get_active()

        # 人格优先级：启用的人格预设 > 配置的 system_prompt > 默认人格（ai_chat 层兜底）
        persona_prompt = str(persona.prompt) if persona else ""

        if record is None:
            if settings.OPENAI_API_KEY or settings.OPENAI_MODEL or settings.QQBOT_OWNER_QQ:
                return resolve_api_profiles({
                    "bot_name": "WhaleChan",
                    "bot_qq": 0,
                    "owner_qq": settings.QQBOT_OWNER_QQ,
                    "auto_reply_probability": 0.05,
                    "context_message_count": 20,
                    "ai_timeout": 180.0,
                    "enabled": bool(settings.OPENAI_API_KEY or settings.OPENAI_MODEL),
                    "provider": settings.QQBOT_AI_PROVIDER,
                    "tools_enabled": True,
                    "use_temperature": True,
                    "model": settings.OPENAI_MODEL,
                    "base_url": settings.OPENAI_BASE_URL,
                    "api_key": settings.OPENAI_API_KEY,
                    "temperature": 0.7,
                    "system_prompt": persona_prompt,
                    "updated_time": None,
                })
            return None

        return resolve_api_profiles({
            "bot_name": record.bot_name or "WhaleChan",
            "bot_qq": int(record.bot_qq or 0),
            "owner_qq": int(record.owner_qq or 0),
            "auto_reply_probability": float(record.auto_reply_probability),
            "context_message_count": int(record.context_message_count) if record.context_message_count is not None else 20,
            "ai_timeout": float(record.ai_timeout) if record.ai_timeout is not None else 180.0,
            "enabled": record.enabled,
            "api_profiles": record.api_profiles,
            "active_profile_id": record.active_profile_id,
            "auto_failover": record.auto_failover,
            "provider": record.provider,
            "tools_enabled": record.tools_enabled,
            "use_temperature": record.use_temperature,
            "model": record.model or (settings.OPENAI_MODEL if record.provider == "openai" else ""),
            "base_url": record.base_url or (settings.OPENAI_BASE_URL if record.provider == "openai" else ""),
            "api_key": CryptoUtil.decrypt_or_keep(record.api_key) or (settings.OPENAI_API_KEY if record.provider == "openai" else ""),
            "temperature": record.temperature,
            "system_prompt": persona_prompt or record.system_prompt,
            "updated_time": record.updated_time,
        })
