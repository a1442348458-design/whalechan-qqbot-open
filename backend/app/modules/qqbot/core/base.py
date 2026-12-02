"""QQ 机器人插件开发基座：插件基类、装饰器与执行上下文。

插件作者只需要关注三件事：
1. 在插件目录（默认 ``backend/qq_plugins/``）下建一个目录，写 ``plugin.toml`` 元数据；
2. 写 ``plugin.py`` 定义 ``QQPlugin`` 子类；
3. 用 ``@command`` 声明命令（``#命令 参数1 参数2`` 触发）、用 ``@ai_tool`` 声明可供 AI 调用的工具。

设计说明：
- 本模块不依赖 langchain：``@ai_tool`` 仅做「标记」，包装为 LangChain 工具的动作
  由 ``ai_chat`` 层在构建会话时完成，框架核心保持轻量、可独立测试；
- 插件实例由加载器（``loader.py``）创建，元数据来自 plugin.toml，宿主能力通过上下文注入。
"""

import inspect
from collections.abc import Awaitable, Callable
from contextvars import ContextVar, Token
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

# ── 装饰器标记（标记挂在函数属性上，供加载器扫描） ──────────────────────

COMMAND_ATTR = "__qq_command__"
AI_TOOL_ATTR = "__qq_ai_tool__"


@dataclass
class CommandSpec:
    """命令声明"""

    name: str = ""
    help: str = ""
    usage: str = ""


@dataclass
class AiToolSpec:
    """AI 工具声明"""

    name: str = ""
    description: str = ""


def command(name: str = "", *, help: str = "", usage: str = "") -> Callable:
    """声明命令处理器：``#命令 参数1 参数2`` 触发。

    Args:
        name: 命令名（默认取方法名），如 ``@command("天气")`` → ``#天气 北京``。
        help: 帮助文案（插件列表与帮助信息展示）。
        usage: 用法示例，如 ``#天气 北京``。

    Example:
        >>> @command("天气", help="查询城市天气", usage="#天气 北京")
        ... async def weather(self, ctx: CommandContext) -> str:
        ...     ...
    """

    def decorator(func: Callable) -> Callable:
        setattr(func, COMMAND_ATTR, CommandSpec(name=name or func.__name__, help=help, usage=usage))
        return func

    return decorator


def ai_tool(name: str = "", *, description: str = "") -> Callable:
    """声明 AI 工具：该方法会被包装为 LangChain 工具，供 AI 根据用户意图调用。

    方法参数（含类型注解）会自动生成工具入参 schema，函数返回值（str）作为工具结果。

    Args:
        name: 工具名（默认取方法名）。
        description: 工具描述（**重要**：AI 依据描述判断何时调用，请写清楚用途与参数含义）。

    Example:
        >>> @ai_tool(description="查询指定城市的当前天气。参数 city：城市名，如北京")
        ... async def query_weather(self, city: str) -> str:
        ...     ...
    """

    def decorator(func: Callable) -> Callable:
        setattr(func, AI_TOOL_ATTR, AiToolSpec(name=name or func.__name__, description=description))
        return func

    return decorator


# ── 元数据与上下文 ─────────────────────────────────────────────────────


@dataclass
class PluginMeta:
    """插件元数据（来自 plugin.toml，缺省字段有默认值）"""

    name: str = ""                      # 唯一标识（默认目录名）
    title: str = ""                     # 显示名
    version: str = "1.0.0"              # 版本号
    description: str = ""               # 描述（面向管理员/AI 的技术说明）
    help_text: str = ""                 # 面向普通用户的功能一句话描述（帮助图展示用；为空则回退 description）
    author: str = ""                    # 作者
    default_enabled: bool = True        # 首次加载时的默认启用状态（已被管理接口修改过则以持久化状态为准）
    default_as_tool: bool = True        # 默认是否可被 AI 作为工具调用
    show_in_help: bool = True           # 是否在帮助图 / 帮助清单中展示（管理类、敏感功能可设为 false 隐藏）
    help_priority: int = 0              # 帮助图中优先展示数值较大的插件


class BotHost(Protocol):
    """宿主能力协议（由 QqBotService 实现，插件经上下文调用）"""

    async def send_text(self, text: str, *, group_id: int | None = None, user_id: int | None = None, reply_to: int | None = None) -> Any:
        """发送文本消息（group_id / user_id 二选一）"""
        ...

    async def send_segments(self, segments: list[dict[str, Any]], *, group_id: int | None = None, user_id: int | None = None) -> Any:
        """发送消息段数组（文本+图片混排等）"""
        ...

    async def upload_group_file(self, group_id: int, file: str, name: str) -> Any:
        """通过 OneBot 上传群文件。"""
        ...

    async def upload_private_file(self, user_id: int, file: str, name: str) -> Any:
        """通过 OneBot 发送私聊文件。"""
        ...

    async def send_forward(self, nodes: list[dict[str, Any]], *, group_id: int | None = None, user_id: int | None = None, timeout: float | None = None) -> Any:
        """发送合并转发消息（「聊天记录」形式）。

        nodes 每项为 ``{"user_id": "123", "nickname": "昵称", "content": [消息段]}``
        或标准 ``{"type": "node", "data": {...}}``。
        """
        ...

    async def get_group_member_nickname(self, group_id: int, user_id: int) -> str:
        """查询群成员昵称；查不到返回空字符串。"""
        ...

    async def find_group_members(self, group_id: int, name: str) -> list[dict[str, Any]]:
        """按群名片或昵称查询成员，重名时返回多个候选。"""
        ...

    async def trigger_ai_reply(self, message: Any, text: str) -> bool:
        """触发一次 AI 聊天并回复到来源会话（供插件消息兜底钩子调用）。

        内部负责：读取 AI 配置、判定是否启用、执行 AI 对话（含插件工具）并回复。
        返回是否已接管该消息（AI 已启用并尝试回复；未启用或失败返回 False）。
        """
        ...

    async def get_ai_runtime_config(self) -> dict[str, Any] | None:
        """读取 AI 运行时配置（未配置时返回 None）。

        含 ``auto_reply_probability`` / ``owner_qq`` / ``bot_name`` 等管理端配置项，
        供插件读取全局配置使用（典型：概率自动回复插件读取概率值）。
        注意：返回值含解密后的 ``api_key``，插件请勿外传。
        """
        ...

    async def fetch_group_msg_history(
        self,
        group_id: int,
        *,
        count: int = 1000,
        message_seq: int | None = None,
        reverse_order: bool = False,
    ) -> list[dict[str, Any]]:
        """拉取群历史消息（NapCat 扩展接口 ``get_group_msg_history``；可回溯插件启用前的消息）。

        - 不传 ``message_seq``：最新 count 条（时间升序）；
        - ``message_seq=当前最早一条的 seq`` + ``reverse_order=True``：向前翻页取更早的
          count 条（含锚点消息，调用方按 message_id 去重）。

        仅 NapCat 等实现了该扩展的协议端支持；失败抛异常，由调用方兜底。
        """
        ...

    async def get_group_list(self) -> list[dict[str, Any]]:
        """查询机器人加入的全部群（含 ``group_id`` / ``group_name`` 等字段；失败返回空列表）。

        供订阅自动配置、批量推送等场景使用。
        """
        ...


class PluginContext:
    """插件运行时上下文（框架注入）：提供宿主发送能力与插件自身信息。"""

    def __init__(self, *, host: BotHost, plugin_dir: Path, plugin_name: str) -> None:
        self.host = host                    # 宿主发送能力（主动推送消息时使用）
        self.plugin_dir = plugin_dir        # 插件所在目录（读取插件自带的资源文件）
        self.plugin_name = plugin_name      # 插件名

    async def send_text(self, text: str, *, group_id: int | None = None, user_id: int | None = None, reply_to: int | None = None) -> Any:
        """便捷转换：发送文本消息"""
        return await self.host.send_text(text, group_id=group_id, user_id=user_id, reply_to=reply_to)

    async def send_segments(self, segments: list[dict[str, Any]], *, group_id: int | None = None, user_id: int | None = None) -> Any:
        """便捷转换：发送消息段数组"""
        return await self.host.send_segments(segments, group_id=group_id, user_id=user_id)

    async def send_forward(self, nodes: list[dict[str, Any]], *, group_id: int | None = None, user_id: int | None = None) -> Any:
        """便捷转换：发送合并转发消息（聊天记录形式）"""
        return await self.host.send_forward(nodes, group_id=group_id, user_id=user_id)


class MessageSourceContext:
    """消息来源上下文基类：提供来源信息与回复/发送便捷方法。

    命令（``CommandContext``）与 AI 工具（``AiToolContext``）共享这些能力。
    """

    def __init__(self, *, host: BotHost, message: Any) -> None:
        self._host = host
        self.message = message              # 统一消息（GroupMessage / PrivateMessage）

    @property
    def host(self) -> BotHost:
        """宿主能力（发送消息、触发 AI 等）"""
        return self._host

    # ── 消息来源信息 ──

    @property
    def message_type(self) -> str:
        return getattr(self.message, "message_type", "")

    @property
    def is_group(self) -> bool:
        return self.message_type == "group"

    @property
    def group_id(self) -> int | None:
        return getattr(self.message, "group_id", None)

    @property
    def group_name(self) -> str:
        return getattr(self.message, "group_name", "")

    @property
    def user_id(self) -> int:
        return int(getattr(self.message, "user_id", 0))

    @property
    def message_id(self) -> int:
        return int(getattr(self.message, "message_id", 0))

    @property
    def sender_nickname(self) -> str:
        sender = getattr(self.message, "sender", None)
        return getattr(sender, "nickname", "") or str(self.user_id)

    async def read_quoted_message(self) -> dict[str, Any]:
        """读取当前消息引用的内容，并验证引用来自同一会话。"""
        ids = [str(seg.data.get("id", "")) for seg in self.message.message if seg.type == "reply"]
        if len(ids) != 1 or not ids[0].lstrip("-").isdigit():
            raise ValueError("请引用一条消息后再使用")
        data = await self._host.read_conversation_data("get_msg", {"message_id": int(ids[0])})
        if not isinstance(data, dict):
            raise ValueError("引用消息返回格式异常")
        if self.is_group:
            if str(data.get("group_id")) != str(self.group_id):
                raise ValueError("引用消息不属于当前群")
        else:
            if data.get("message_type") != "private":
                raise ValueError("引用消息不属于当前私聊")
            participants = {str(data.get("user_id")), str(data.get("target_id"))}
            if str(self.user_id) not in participants or not participants <= {str(self.user_id), str(self.message.self_id)}:
                raise ValueError("无法确认引用消息属于当前私聊")
        return data

    # ── 回复便捷方法 ──

    async def reply(self, text: str, *, quote: bool = True) -> Any:
        """回复到来源会话（群聊回群、私聊回人），默认引用原消息。"""
        return await self._host.send_text(
            text,
            group_id=self.group_id if self.is_group else None,
            user_id=None if self.is_group else self.user_id,
            reply_to=self.message_id if quote and self.message_id else None,
        )

    async def reply_segments(self, segments: list[dict[str, Any]], *, quote: bool = False) -> Any:
        """以消息段数组回复来源会话（图文混排等）"""
        if quote and self.message_id:
            from app.modules.message.websocket.schema import OutReplyDataSchema

            segments = [{"type": "reply", "data": OutReplyDataSchema(id=str(self.message_id)).model_dump()}, *segments]
        return await self._host.send_segments(
            segments,
            group_id=self.group_id if self.is_group else None,
            user_id=None if self.is_group else self.user_id,
        )

    async def reply_forward(self, nodes: list[dict[str, Any]]) -> Any:
        """以合并转发消息（聊天记录形式）回复到来源会话。

        nodes 每项为 ``{"user_id": "123", "nickname": "昵称", "content": [消息段]}``。
        """
        return await self._host.send_forward(
            nodes,
            group_id=self.group_id if self.is_group else None,
            user_id=None if self.is_group else self.user_id,
        )

    async def reply_file(self, file: str, name: str) -> Any:
        """以文件附件回复来源群聊或私聊。"""
        if self.is_group:
            group_id = self.group_id
            if group_id is None:
                raise ValueError("群聊消息缺少群 ID")
            return await self._host.upload_group_file(group_id, file, name)
        return await self._host.upload_private_file(self.user_id, file, name)

    async def group_member_nickname(self, group_id: int, user_id: int) -> str:
        """查询群成员昵称（查不到返回空字符串）。"""
        return await self._host.get_group_member_nickname(group_id, user_id)


class CommandContext(MessageSourceContext):
    """命令执行上下文（框架构造，传给 ``@command`` 方法）。

    提供消息来源信息与回复/发送便捷方法：
    - ``ctx.reply("文本")`` 默认回复到来源会话并引用原消息；
    - ``ctx.args`` / ``ctx.args_text`` 为命令参数（``#cmd a b`` → ["a", "b"] / "a b"）；
    - ``ctx.group_id`` / ``ctx.user_id`` 二选一可判断群聊/私聊。
    """

    def __init__(
        self,
        *,
        host: BotHost,
        message: Any,
        command: str,
        args: list[str],
        args_text: str,
        plugin_name: str,
    ) -> None:
        super().__init__(host=host, message=message)
        self.command = command              # 命令名
        self.args = args                    # 参数列表（按空白切分）
        self.args_text = args_text          # 原始参数字符串
        self.plugin_name = plugin_name      # 处理该命令的插件名


# ── AI 工具上下文（contextvar：供 @ai_tool 方法获知「谁在问」） ──────────

_ai_tool_context: ContextVar["AiToolContext | None"] = ContextVar("qqbot_ai_tool_context", default=None)


class AiToolContext(MessageSourceContext):
    """AI 工具执行上下文。

    AI（LangChain Agent）调用插件工具时无法像命令那样传入 ctx 参数。
    框架会在「发起 AI 对话前」把当前消息上下文写入 contextvar，
    工具方法内通过 ``get_ai_tool_context()`` 获取（非对话场景返回 None）。

    典型用法（如"给当前用户创建定时任务"这类需要知道来源会话的工具）::

        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        return f"来自：{'群' if ctx.is_group else '私聊'} {ctx.group_id or ctx.user_id}"
    """

    def __init__(self, *, host: BotHost, message: Any, conversation_key: str = "", direct_message: Any = None) -> None:
        super().__init__(host=host, message=message)
        self.direct_message = message if direct_message is None else direct_message  # 合并补发消息前的原始发言
        self.conversation_key = conversation_key    # 会话标识（群聊 group:{id} / 私聊 private:{id}）
        self.sent_media = False  # 本轮工具已成功向来源会话发送图片等结果，后续模型失败不再误报整轮失败。


def set_ai_tool_context(context: AiToolContext) -> Token:
    """写入当前 AI 工具上下文（service 在发起 AI 对话前调用），返回重置令牌。"""
    return _ai_tool_context.set(context)


def reset_ai_tool_context(token: Token) -> None:
    """恢复 AI 工具上下文（对话结束后调用，与 set 成对使用）。"""
    _ai_tool_context.reset(token)


def get_ai_tool_context() -> AiToolContext | None:
    """获取当前 AI 工具上下文（仅 AI 对话触发的工具调用中可用，其余场景为 None）。"""
    return _ai_tool_context.get()


# ── 插件基类 ───────────────────────────────────────────────────────────


class QQPlugin:
    """QQ 机器人插件基类。

    子类约定（详见 ``qq_plugins/README.md``）：
    - 元数据由同目录 ``plugin.toml`` 提供，框架读取后注入 ``self.meta``；
    - ``@command`` 方法签名固定为 ``async def xxx(self, ctx: CommandContext) -> str | None``，
      返回值（字符串）会自动回复到来源会话，返回 None 表示插件已自行回复；
    - ``@ai_tool`` 方法签名自由（参数带类型注解，返回值 str），由 AI 按需调用；
    - 可选覆写 ``on_load`` / ``on_unload`` 生命周期钩子；
    - 可选覆写 ``on_message`` 观察**每条**消息（只读不接管，适合记录/统计类插件）；
    - 可选覆写 ``get_keywords`` / ``on_keyword`` 实现「关键词触发」——
      消息文本的首个词命中关键词时直接触发（无需 ``#`` 前缀、也无需 @机器人）。

    关键词触发（可选）：适合「说一个词就出图 / 出结果」的轻量交互场景（如表情包）。
    覆写 ``get_keywords()`` 返回 ``关键词 -> 描述`` 映射；命中后框架调用 ``on_keyword(ctx)``，
    其中 ``ctx.command`` 为命中的关键词、``ctx.args`` 为关键词之后的剩余参数。
    """

    #: 是否接受「@机器人 + 引用某条消息」的消息进入 ``on_fallback``。
    #:
    #: 背景：QQ 客户端「回复」某条消息时**会自动带上 @机器人**，而 @机器人 的消息
    #: 默认全部交给 AI 对话处理，插件收不到——依赖「引用某条消息发言」交互的插件
    #: （如 TRPG 跑团）会因此失效。声明为 ``True`` 后，仅当消息同时满足
    #: 「@机器人」且「含 reply 段」时，框架仍会调用本插件的 ``on_fallback``；
    #: 插件若判定与己无关（返回 ``False``），消息照常回落给 AI 对话，不影响 @机器人 聊天。
    #:
    #: 默认 ``False``：保持「@机器人 一律走 AI 对话」的既有行为，其余插件不受影响。
    accepts_at_reply: bool = False

    #: 接收 @机器人的明确请求，由插件判断是否接管，其余消息继续走 AI 对话。
    accepts_at_mention: bool = False

    #: 私聊是否在通用 AI 前进入 on_fallback；仅有私聊会话流程的插件显式开启。
    #: 默认关闭，保持私聊直接回复，不套用群聊的概率自动回复。
    accepts_private: bool = False

    #: 显式允许与参数连写的已注册关键词；其他关键词仍按完整首词匹配。
    keyword_prefixes: tuple[str, ...] = ()

    def __init__(self, meta: PluginMeta, context: PluginContext) -> None:
        self.meta = meta
        self.context = context

    # ── 生命周期（可选覆写） ──

    async def on_load(self) -> None:
        """插件加载完成回调（可做初始化：读配置、建连接等）"""

    async def on_unload(self) -> None:
        """插件卸载回调（清理资源）"""

    # ── 关键词触发（可选覆写） ──

    def get_keywords(self) -> dict[str, str]:
        """返回本插件的关键词映射：``关键词 -> 描述``（供框架建立索引与帮助展示）。

        消息文本的**首个词**（按空白切分）命中关键词时，框架调用 :meth:`on_keyword`。
        默认返回空字典（即不启用关键词触发）。关键词在全部插件范围内唯一，
        冲突时保留先加载者；需要支持与参数连写的词还须加入 ``keyword_prefixes``。
        """
        return {}

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        """消息命中本插件关键词时被调用。

        - ``ctx.command``：命中的关键词；
        - ``ctx.args`` / ``ctx.args_text``：关键词之后的剩余参数（目标、文字等）；
        - 返回值（字符串）自动回复到来源会话，返回 None 表示插件已自行回复。

        默认返回 None（不处理）。
        """
        return None

    # ── 消息兜底（可选覆写） ──

    async def on_fallback(self, ctx: AiToolContext) -> bool:
        """消息兜底处理（可选覆写）：接管「未命中命令/关键词、也不属于 AI 直接触发」的普通消息。

        当一条文本消息未命中命令 / 帮助 / 关键词，且不属于「@机器人 / 私聊」
        （这些默认由框架直接交给 AI）时，框架会按加载顺序调用各启用插件的本方法，
        给插件一个接管普通消息的机会（典型：AI 概率自动回复插件）。
        accepts_private=True 时也接收私聊；未接管时照常回落到通用 AI。

        - ``ctx``：消息来源上下文（含 ``group_id`` / ``user_id`` / ``conversation_key`` / ``reply`` 等）；
        - 返回 ``True`` 表示已处理该消息，框架停止后续 AI 聊天兜底；
        - 返回 ``False`` 表示未处理，继续交给下一个插件（默认返回 False）。

        调用前框架已统一完成插件级黑/白名单校验，插件无需重复检查。
        """
        return False

    # ── 消息观察（可选覆写；只读，不参与接管） ──

    async def on_message(self, ctx: MessageSourceContext) -> None:
        """消息观察钩子（可选覆写）：**每条**消息都会调用一次，供插件做记录/统计类处理。

        与 ``on_fallback`` 不同，本钩子用于「只观察不接管」的场景（典型：群日报插件逐条记录消息）：

        - 接收**全部**消息（含纯图片等非文本消息；机器人自己发送的消息与系统级黑名单命中的消息除外），
          且**先于**命令 / 关键词 / 兜底 / AI 聊天处理被调用；
        - 返回值被忽略——插件**不能**通过本钩子接管消息流程；
        - 单个插件抛错会被框架隔离（记日志后继续），不影响其他插件与消息主流程；
        - 调用前框架已统一完成插件级黑/白名单校验（与命令 / 关键词 / 兜底语义一致）。

        高频钩子（每条消息都会触发），实现应保持轻量、避免阻塞。
        """


# ── 扫描工具（供加载器收集命令与 AI 工具） ─────────────────────────────


def collect_command_methods(instance: QQPlugin) -> dict[str, Callable[[CommandContext], Awaitable[Any]]]:
    """收集实例上的命令处理器：``命令名 -> 方法``"""
    result: dict[str, Callable] = {}
    for _, method in inspect.getmembers(instance, predicate=inspect.ismethod):
        spec: CommandSpec | None = getattr(method, COMMAND_ATTR, None)
        if spec is not None:
            result[spec.name] = method
    return result


def collect_ai_tool_methods(instance: QQPlugin) -> dict[str, tuple[AiToolSpec, Callable]]:
    """收集实例上的 AI 工具方法：``工具名 -> (声明, 方法)``"""
    result: dict[str, tuple[AiToolSpec, Callable]] = {}
    for _, method in inspect.getmembers(instance, predicate=inspect.ismethod):
        spec: AiToolSpec | None = getattr(method, AI_TOOL_ATTR, None)
        if spec is not None:
            result[spec.name] = (spec, method)
    return result


def get_command_spec(func: Callable) -> CommandSpec | None:
    """读取函数上的命令声明"""
    return getattr(func, COMMAND_ATTR, None)
