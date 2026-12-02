"""消息模块服务层：编排「接收 → 解析 → 分发」与「发送 → 响应匹配」全流程。

职责边界：
- 组装 client（连接层）/ adapter（协议层）/ dispatcher（分发层）/ crud（数据层），并管理它们的协作；
- 管理服务生命周期（随应用启动 / 停止）；
- 对上层（controller / 外部业务）提供发送消息、状态查询、记录落库、处理器注册能力；
- 不实现底层网络通信（client 负责），不解析协议细节（adapter 负责）。

并发模型：
- 连接层收到数据 → 立即入队（不阻塞接收）；
- 单 worker 串行消费队列（保证消息按到达顺序处理）；
- action 响应通过 echo 匹配回对应的等待 Future（请求-响应）。
"""

import asyncio
import contextlib
from contextvars import ContextVar
from datetime import datetime
from typing import Any, ClassVar
from uuid import uuid4

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.enums import RET
from app.config.setting import settings
from app.core.base_schema import AuthSchema, CoreUserSchema, PageResultSchema
from app.core.database import async_db_session
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.utils.common_util import search_to_dict

from ..qq_official.adapter import OfficialQQAdapter, OfficialQQEvent
from ..qq_official.client import OfficialQQClient, OfficialQQDelivery
from .adapter import MessageAdapter
from .client import (
    ClientNotConnectedError,
    ConnectionState,
    WebSocketClient,
    build_ws_url,
    mask_ws_url,
)
from .crud import MessageRecordCRUD
from .handler import (
    MessageDispatcher,
    MessageHandlerFunc,
    create_echo_handler,
    create_record_handler,
)
from .message import (
    GroupMessage,
    HeartbeatMessage,
    MetaEventMessage,
    NoticeMessage,
    PrivateMessage,
    RequestMessage,
    UnifiedMessage,
    UnknownMessage,
)
from .schema import (
    ActionResponseSchema,
    MessageRecordCreateSchema,
    MessageRecordOutSchema,
    MessageRecordQueryParam,
)

# 后台任务（非 HTTP 请求上下文）使用的系统身份：不做数据权限过滤、不填充审计人
_SYSTEM_AUTH = AuthSchema(
    user=CoreUserSchema(id=0, username="system", name="系统任务", is_superuser=True),
    permissions=["*:*:*"],
)

# action 响应等待超时（秒）：仅作「服务端异常」兜底。
# 注：2026-10-12 已修复「响应被串行业务队列阻塞」的死锁（见 ``_on_raw``）——
# 此前处理器内发送的消息实际已送达却等不到响应，误报「消息发送超时」；修复后正常应毫秒级返回。
_SEND_TIMEOUT = 60.0

# 待处理队列上限（防备瞬间洪峰；满则丢弃并告警）
_QUEUE_MAX_SIZE = 2000
_official_delivery: ContextVar[OfficialQQDelivery | None] = ContextVar("official_qq_delivery", default=None)


class MessageWebSocketService:
    """消息 WebSocket 服务（进程内单例）。"""

    _instance: ClassVar["MessageWebSocketService | None"] = None

    def __init__(self) -> None:
        self.adapter = MessageAdapter()
        self.dispatcher = MessageDispatcher()
        self.client: WebSocketClient | None = None
        self._official: OfficialQQClient | None = None

        self._queue: asyncio.Queue[UnifiedMessage | OfficialQQDelivery] = asyncio.Queue(maxsize=_QUEUE_MAX_SIZE)
        self._official_queue_reservations = 0
        self._worker_task: asyncio.Task | None = None
        self._pending: dict[str, asyncio.Future[ActionResponseSchema]] = {}
        self._started = False
        self._builtin_registered = False

        # 运行观测（status 接口用）
        self._self_id: int | None = None
        self._nickname: str = ""
        self._heartbeat_interval = 0
        self._connected_before = False
        self._last_event_at: datetime | None = None
        self._recv_count = 0
        self._send_count = 0

    @classmethod
    def instance(cls) -> "MessageWebSocketService":
        """获取进程内单例（服务未启动时也可安全调用，仅提供状态与注册能力）"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ================================================= #
    # ******************* 生命周期 ********************* #
    # ================================================= #

    async def start(self) -> bool:
        """启动消息服务（幂等）。

        Returns:
            服务是否处于运行状态（配置未启用 / 未配置地址时返回 False）。
        """
        if self._started:
            logger.debug("消息 WebSocket 服务已在运行，跳过重复启动")
            return True
        if settings.MESSAGE_TRANSPORT == "qq_official":
            try:
                self._official = OfficialQQClient(
                    settings.QQBOT_OFFICIAL_APP_ID,
                    settings.QQBOT_OFFICIAL_APP_SECRET.get_secret_value(),
                    sandbox=settings.QQBOT_OFFICIAL_SANDBOX,
                )
            except ValueError as exc:
                logger.warning("QQ 官方消息服务启动失败: {}", exc)
                return False
            self._register_builtin_handlers()
            self._self_id = int(self._official.adapter.app_id)
            self._worker_task = asyncio.create_task(self._consume_loop(), name="message-qq-official-worker")
            self._started = True
            logger.info("QQ 官方消息服务已启动，等待 Webhook 回调")
            return True
        if not settings.MESSAGE_WS_ENABLED:
            logger.info("消息 WebSocket 服务未启用（MESSAGE_WS_ENABLED=false），跳过启动")
            return False
        if not settings.MESSAGE_WS_URL:
            logger.warning("消息 WebSocket 服务地址未配置（MESSAGE_WS_URL 为空），跳过启动")
            return False

        self._register_builtin_handlers()

        # 每次启动重建客户端，保证读取到最新配置
        self.client = WebSocketClient(
            url=build_ws_url(settings.MESSAGE_WS_URL, settings.MESSAGE_WS_ACCESS_TOKEN),
            on_message=self._on_raw,
            reconnect_interval=settings.MESSAGE_WS_RECONNECT_INTERVAL,
            reconnect_max_interval=settings.MESSAGE_WS_RECONNECT_MAX_INTERVAL,
            silence_timeout=settings.MESSAGE_WS_SILENCE_TIMEOUT,
        )
        self._worker_task = asyncio.create_task(self._consume_loop(), name="message-ws-worker")
        await self.client.start()
        self._started = True
        logger.info("消息 WebSocket 服务已启动: {}", mask_ws_url(self.client.url))
        return True

    async def stop(self) -> None:
        """停止消息服务（幂等）：断开连接、终止消费循环、清理在途请求"""
        self._started = False

        if self.client is not None:
            await self.client.stop()

        if self._worker_task is not None:
            self._worker_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._worker_task
            self._worker_task = None

        if self._official is not None:
            await self._official.close()
            self._official = None
            while not self._queue.empty():
                self._queue.get_nowait()
                self._queue.task_done()

        for future in self._pending.values():
            if not future.done():
                future.cancel()
        self._pending.clear()

        logger.info("消息 WebSocket 服务已停止")

    # ================================================= #
    # ******************* 消息管道 ********************* #
    # ================================================= #

    @property
    def official_adapter(self) -> OfficialQQAdapter | None:
        return self._official.adapter if self._started and self._official else None

    async def enqueue_official_event(self, adapter: OfficialQQAdapter, event: OfficialQQEvent, redis: Redis) -> bool:
        """同一条平台投递只入队一次。未能入队时允许平台重试。"""
        if self.official_adapter is not adapter:
            return False
        # 在等待 Redis 前预留队列容量，避免并发回调确认了一个因队列满而无法处理的重复投递。
        if self._queue.qsize() + self._official_queue_reservations >= self._queue.maxsize:
            return False
        self._official_queue_reservations += 1
        key = f"qq_official:delivery:{event.delivery_key}"
        try:
            if not await redis.set(key, "1", ex=3600, nx=True):
                return True
            if self.official_adapter is not adapter:
                await redis.delete(key)
                return False
            self._queue.put_nowait(OfficialQQDelivery(event, redis))
        except RedisError:
            logger.warning("QQ 官方消息去重失败，等待平台重试")
            return False
        finally:
            self._official_queue_reservations -= 1
        self._recv_count += 1
        return True

    async def _on_raw(self, raw: str) -> None:
        """连接层回调：action 响应走「快速通道」立即唤醒等待者，业务消息入队串行处理。

        ⚠️ 响应必须绕过业务队列：队列由处理器**串行**消费（dispatch 内联 await），
        而处理器执行期间会等待 action 响应（发送消息 / 查询历史等）；若响应也排在
        队列里，就会形成「处理器等响应、响应等处理器结束」的死锁——表现为动作
        超时（但消息实际已发出），且队列被长时间卡住、后续消息延迟处理。
        """
        try:
            parsed = self.adapter.parse(raw)
        except Exception as e:
            logger.warning("消息解析失败: {}", e)
            return
        if parsed is None:
            return
        self._recv_count += 1

        if isinstance(parsed, ActionResponseSchema):
            # action 调用响应：直接唤醒等待者（不经过业务队列，避免被处理器阻塞）
            future = self._pending.get(parsed.echo)
            if future is not None and not future.done():
                future.set_result(parsed)
            return

        try:
            self._queue.put_nowait(parsed)
        except asyncio.QueueFull:
            logger.warning("消息处理队列已满({})，丢弃消息: {}", self._queue.maxsize, str(parsed)[:120])

    async def _consume_loop(self) -> None:
        """串行消费业务消息队列，保证按到达顺序处理（action 响应不经过本队列）"""
        while True:
            message = await self._queue.get()
            try:
                if isinstance(message, OfficialQQDelivery):
                    token = _official_delivery.set(message)
                    try:
                        await self._process_raw(message.event.message)
                    finally:
                        message.active = False
                        _official_delivery.reset(token)
                else:
                    await self._process_raw(message)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.exception("处理消息失败: {}", e)
            finally:
                self._queue.task_done()

    async def _process_raw(self, message: UnifiedMessage) -> None:
        """单条业务消息处理：状态跟踪 → 打印 → 分发（处理器异常隔离在分发层）"""
        self._track_event(message)
        self._log_event(message)
        await self.dispatcher.dispatch(message)

    def _log_event(self, message: UnifiedMessage) -> None:
        """直接打印处理后的统一消息（结构与 message.py 中的消息类一致）。

        - 群聊/私聊/元事件/未知消息：INFO，完整 JSON 结构；
        - 心跳：DEBUG 级（每 30 秒一条，避免刷屏）。
        """
        if not settings.MESSAGE_WS_LOG_MESSAGES:
            return
        if isinstance(message, HeartbeatMessage):
            logger.debug("{}", message)
            return
        logger.info("{}", message)

    def _track_event(self, message: UnifiedMessage) -> None:
        """跟踪事件更新运行观测状态（不影响消息本身处理）"""
        self._last_event_at = datetime.now()

        if isinstance(message, HeartbeatMessage):
            self._heartbeat_interval = message.interval
            return

        if isinstance(message, MetaEventMessage):
            if message.self_id:
                self._self_id = message.self_id
            if message.sub_type == "connect" and not self._connected_before:
                # 首次连接成功：异步拉取机器人昵称等信息
                self._connected_before = True
                asyncio.get_running_loop().create_task(self._refresh_bot_info())
            return

        if isinstance(message, (GroupMessage, PrivateMessage)) and not message.is_self_sent:
            if message.self_id:
                self._self_id = message.self_id

        if isinstance(message, (NoticeMessage, RequestMessage)) and message.self_id:
            self._self_id = message.self_id

    async def _refresh_bot_info(self) -> None:
        """拉取机器人自身信息（get_login_info），失败不影响主流程"""
        try:
            response = await self._send_action("get_login_info", {}, timeout=_SEND_TIMEOUT)
            if response.ok and isinstance(response.data, dict):
                if response.data.get("user_id"):
                    self._self_id = int(response.data["user_id"])
                self._nickname = str(response.data.get("nickname") or "")
                logger.info("机器人信息已获取: user_id={} nickname={}", self._self_id, self._nickname)
        except Exception as e:
            logger.warning("获取机器人信息失败: {}", e)

    # ================================================= #
    # ******************* 发送消息 ********************* #
    # ================================================= #

    async def send_text(
        self,
        text: str,
        *,
        group_id: int | None = None,
        user_id: int | None = None,
        reply_to: int | None = None,
    ) -> ActionResponseSchema:
        """发送文本消息（可选引用回复）。

        Args:
            text: 文本内容。
            group_id: 群ID（群聊发送）。
            user_id: 用户ID（私聊发送）。
            reply_to: 引用回复的消息ID。
        """
        segments: list[dict[str, Any]] = []
        if reply_to:
            segments.append(self.adapter.build_reply_segment(reply_to))
        segments.append(self.adapter.build_text_segment(text))
        return await self.send_segments(segments, group_id=group_id, user_id=user_id)

    async def send_image(
        self,
        *,
        file: str | None = None,
        base64_data: str | None = None,
        group_id: int | None = None,
        user_id: int | None = None,
    ) -> ActionResponseSchema:
        """发送图片消息（file 与 base64_data 至少提供一个）"""
        raw_value = (base64_data or file or "").strip()
        if not raw_value:
            raise CustomException(msg="图片数据不能为空（file 与 base64_data 至少提供一个）", code=RET.PARAMERR.code)
        segment = self.adapter.build_image_segment(raw_value)
        return await self.send_segments([segment], group_id=group_id, user_id=user_id)

    async def send_reply(
        self,
        message_id: int,
        text: str,
        *,
        group_id: int | None = None,
        user_id: int | None = None,
    ) -> ActionResponseSchema:
        """引用回复消息（reply 段 + text 段）"""
        return await self.send_text(text, group_id=group_id, user_id=user_id, reply_to=message_id)

    async def send_segments(
        self,
        segments: list[dict[str, Any]],
        *,
        group_id: int | None = None,
        user_id: int | None = None,
    ) -> ActionResponseSchema:
        """发送消息段数组（核心发送实现）。

        Args:
            segments: 消息段字典列表，如 ``[{"type": "text", "data": {"text": "hi"}}]``。
            group_id: 群ID（与 user_id 二选一）。
            user_id: 用户ID（与 group_id 二选一）。

        Raises:
            CustomException: 参数非法、服务未连接或服务端返回失败。
        """
        if not segments:
            raise CustomException(msg="发送内容不能为空", code=RET.PARAMERR.code)
        if group_id and user_id:
            raise CustomException(msg="group_id 与 user_id 只能二选一", code=RET.PARAMERR.code)
        if not group_id and not user_id:
            raise CustomException(msg="必须指定 group_id（群聊）或 user_id（私聊）", code=RET.PARAMERR.code)

        if group_id:
            action = "send_group_msg"
            params: dict[str, Any] = {"group_id": group_id, "message": segments}
        else:
            action = "send_private_msg"
            params = {"user_id": user_id, "message": segments}

        response = await self._send_action(action, params, timeout=_SEND_TIMEOUT)
        if not response.ok:
            raise CustomException(msg=f"消息发送失败: {response.error_text}", code=RET.IOERR.code)

        self._send_count += 1
        await self._record_outgoing(segments, group_id=group_id, user_id=user_id, message_id=response.sent_message_id)
        return response

    async def upload_group_file(self, group_id: int, file: str, name: str) -> ActionResponseSchema:
        response = await self._send_action(
            "upload_group_file", {"group_id": group_id, "file": file, "name": name}, timeout=180.0,
        )
        if not response.ok:
            raise CustomException(msg=f"群文件上传失败: {response.error_text}", code=RET.IOERR.code)
        self._send_count += 1
        return response

    async def upload_private_file(self, user_id: int, file: str, name: str) -> ActionResponseSchema:
        response = await self._send_action(
            "upload_private_file", {"user_id": user_id, "file": file, "name": name}, timeout=180.0,
        )
        if not response.ok:
            raise CustomException(msg=f"私聊文件发送失败: {response.error_text}", code=RET.IOERR.code)
        self._send_count += 1
        return response

    async def send_forward(
        self,
        nodes: list[dict[str, Any]],
        *,
        group_id: int | None = None,
        user_id: int | None = None,
        timeout: float | None = None,
    ) -> ActionResponseSchema:
        """发送合并转发消息（「聊天记录」形式）。

        把多条消息打包成一个可点开的聊天记录卡片发送，适合伪造对话、汇总群聊等。

        Args:
            nodes: 转发节点列表，每项两种写法均可：
                - ``{"type": "node", "data": {"user_id": "123", "nickname": "昵称", "content": [消息段]}}``；
                - ``{"user_id": "123", "nickname": "昵称", "content": [消息段]}``（自动补 type/data）。
            group_id: 群ID（与 user_id 二选一）。
            user_id: 用户ID（与 group_id 二选一）。

        Raises:
            CustomException: 参数非法、服务未连接或服务端返回失败。
        """
        if not nodes:
            raise CustomException(msg="转发节点不能为空", code=RET.PARAMERR.code)
        if group_id and user_id:
            raise CustomException(msg="group_id 与 user_id 只能二选一", code=RET.PARAMERR.code)
        if not group_id and not user_id:
            raise CustomException(msg="必须指定 group_id（群聊）或 user_id（私聊）", code=RET.PARAMERR.code)

        normalized: list[dict[str, Any]] = []
        for node in nodes:
            if node.get("type") == "node" and isinstance(node.get("data"), dict):
                normalized.append(node)
                continue
            data = node.get("data") if isinstance(node.get("data"), dict) else node
            normalized.append(
                {
                    "type": "node",
                    "data": {
                        "user_id": str(data.get("user_id", "")),
                        "nickname": str(data.get("nickname", "")),
                        "content": data.get("content", []),
                    },
                },
            )

        if group_id:
            action = "send_group_forward_msg"
            params: dict[str, Any] = {"group_id": group_id, "messages": normalized}
        else:
            action = "send_private_forward_msg"
            params = {"user_id": user_id, "messages": normalized}

        response = await self._send_action(action, params, timeout=_SEND_TIMEOUT if timeout is None else timeout)
        if not response.ok:
            raise CustomException(msg=f"合并转发发送失败: {response.error_text}", code=RET.IOERR.code)

        self._send_count += 1
        return response

    async def get_group_member_info(self, group_id: int, user_id: int) -> dict[str, Any] | None:
        """查询群成员信息（get_group_member_info），失败返回 None。"""
        try:
            response = await self._send_action("get_group_member_info", {"group_id": group_id, "user_id": user_id}, timeout=_SEND_TIMEOUT)
            if response.ok and isinstance(response.data, dict):
                return response.data
        except Exception as e:
            logger.warning("获取群成员信息失败: group={} user={} | {}", group_id, user_id, e)
        return None

    async def get_group_member_list(self, group_id: int) -> list[dict[str, Any]]:
        """实时查询群名片、昵称及 QQ；失败明确上抛，不冒充空群。"""
        response = await self._send_action("get_group_member_list", {"group_id": group_id}, timeout=_SEND_TIMEOUT)
        if not response.ok or not isinstance(response.data, list):
            raise CustomException(msg="查询群成员失败，请稍后重试或直接 @ 目标", code=RET.SERVICE_UNAVAILABLE.code)
        return [item for item in response.data if isinstance(item, dict)]

    async def get_group_list(self) -> list[dict[str, Any]]:
        """获取机器人加入的群列表（``get_group_list``）；失败返回空列表。

        返回项含 ``group_id`` / ``group_name`` / ``member_count`` 等字段。
        """
        try:
            response = await self._send_action("get_group_list", {}, timeout=_SEND_TIMEOUT)
            if response.ok and isinstance(response.data, list):
                return [item for item in response.data if isinstance(item, dict)]
        except Exception as e:
            logger.warning("获取群列表失败: {}", e)
        return []

    async def get_group_info(self, group_id: int) -> dict[str, Any] | None:
        """查询群信息（``get_group_info``：群名 / 人数等）；失败返回 None。"""
        try:
            response = await self._send_action("get_group_info", {"group_id": group_id}, timeout=_SEND_TIMEOUT)
            if response.ok and isinstance(response.data, dict):
                return response.data
        except Exception as e:
            logger.warning("获取群信息失败: group={} | {}", group_id, e)
        return None

    async def get_stranger_info(self, user_id: int) -> dict[str, Any] | None:
        """查询陌生人信息（``get_stranger_info``：昵称等）；失败返回 None。"""
        try:
            response = await self._send_action("get_stranger_info", {"user_id": user_id}, timeout=_SEND_TIMEOUT)
            if response.ok and isinstance(response.data, dict):
                return response.data
        except Exception as e:
            logger.warning("获取用户信息失败: user={} | {}", user_id, e)
        return None

    async def set_group_add_request(
        self,
        flag: str,
        *,
        sub_type: str = "invite",
        approve: bool = True,
        reason: str = "",
    ) -> ActionResponseSchema:
        """同意 / 拒绝群请求或群邀请（``set_group_add_request``）。

        Args:
            flag: 请求事件中的 ``flag``。
            sub_type: ``add``（加群申请）/ ``invite``（邀请机器人入群）。
            approve: 是否同意。
            reason: 拒绝理由（仅拒绝时生效）。

        Raises:
            CustomException: 服务未连接或服务端返回失败。
        """
        params: dict[str, Any] = {"flag": flag, "sub_type": sub_type, "approve": approve}
        if reason and not approve:
            params["reason"] = reason
        response = await self._send_action("set_group_add_request", params, timeout=_SEND_TIMEOUT)
        if not response.ok:
            raise CustomException(msg=f"处理群邀请失败: {response.error_text}", code=RET.IOERR.code)
        return response

    async def set_group_leave(self, group_id: int) -> ActionResponseSchema:
        """退出群聊（``set_group_leave``）。

        Raises:
            CustomException: 服务未连接或服务端返回失败。
        """
        response = await self._send_action("set_group_leave", {"group_id": group_id}, timeout=_SEND_TIMEOUT)
        if not response.ok:
            raise CustomException(msg=f"退出群失败: {response.error_text}", code=RET.IOERR.code)
        return response

    async def get_group_msg_history(
        self,
        group_id: int,
        *,
        count: int = 1000,
        message_seq: int | None = None,
        reverse_order: bool = False,
    ) -> list[dict[str, Any]]:
        """拉取群历史消息（NapCat 扩展接口 ``get_group_msg_history``）。

        - 不传 ``message_seq``：返回**最新** count 条（按时间升序）；
        - 传 ``message_seq=当前最早一条的 seq`` 且 ``reverse_order=True``：**向前翻页**，
          返回更早的 count 条（结果含锚点消息本身，调用方需按 message_id 去重）。

        Raises:
            CustomException: 服务未就绪 / 响应超时 / 接口调用失败（如实现不支持该接口）。
        """
        params: dict[str, Any] = {"group_id": group_id, "count": count}
        if message_seq is not None:
            params["message_seq"] = message_seq
            params["reverse_order"] = reverse_order
        response = await self._send_action("get_group_msg_history", params, timeout=_SEND_TIMEOUT)
        if not response.ok:
            raise CustomException(msg=f"获取群历史消息失败: {response.message or response.wording or response.retcode}", code=RET.BAD_REQUEST.code)
        data = response.data if isinstance(response.data, dict) else {}
        return list(data.get("messages") or [])

    async def read_qq_data(self, action: str, params: dict[str, Any]) -> Any:
        """NapCat 会话查询接口；只允许明确列出的只读动作。"""
        allowed = {
            "get_group_msg_history", "get_friend_msg_history", "get_group_root_files",
            "get_group_files_by_folder", "get_group_file_url", "_get_group_notice",
            "get_essence_msg_list", "get_group_info", "get_group_file_system_info",
            "get_group_member_info", "get_group_member_list", "get_group_shut_list",
            "get_msg", "get_forward_msg",
            "ArkSharePeer", "ArkShareGroup",
        }
        if action not in allowed:
            raise ValueError("不支持的只读查询动作")
        response = await self._send_action(action, params, timeout=_SEND_TIMEOUT)
        if not response.ok:
            raise CustomException(msg=f"QQ 查询失败: {response.error_text}", code=RET.BAD_REQUEST.code)
        if response.data is None:
            raise ValueError("QQ 查询未返回数据，请稍后重试")
        return response.data

    async def perform_qq_action(self, action: str, params: dict[str, Any]) -> Any:
        """执行内置工具允许的 QQ 操作。"""
        allowed = {"group_poke", "friend_poke", "set_msg_emoji_like", "_send_group_notice", "set_group_ban", "set_essence_msg", "set_group_card",
                   "set_group_kick", "set_group_whole_ban", "set_group_name", "delete_essence_msg", "_del_group_notice"}
        if action not in allowed:
            raise ValueError("不支持的 QQ 操作")
        response = await self._send_action(action, params, timeout=_SEND_TIMEOUT)
        if not response.ok:
            raise CustomException(msg=f"QQ 操作失败: {response.error_text}", code=RET.BAD_REQUEST.code)
        return response.data

    async def _send_action(self, action: str, params: dict[str, Any], timeout: float = _SEND_TIMEOUT) -> ActionResponseSchema:
        """发送 action 并等待其响应（echo 匹配）。

        Raises:
            CustomException: 服务未连接或等待响应超时。
        """
        if action in {"send_group_msg", "send_group_forward_msg", "upload_group_file"}:
            from app.modules.qqbot.access.service import AccessService

            if AccessService.instance().is_globally_blocked(group_id=params["group_id"]):
                raise CustomException(msg="目标群已加入系统黑名单，已跳过发送", code=RET.FORBIDDEN.code)

        if self._official is not None and self._started:
            try:
                async with asyncio.timeout(timeout):
                    return await self._official.send_action(action, params, _official_delivery.get())
            except TimeoutError as exc:
                raise CustomException(msg="QQ 官方消息请求超时", code=RET.TIMEOUT.code) from exc

        client = self.client
        if client is None:
            raise CustomException(msg="消息服务未启动", code=RET.SERVICE_UNAVAILABLE.code)

        echo = uuid4().hex
        payload = self.adapter.build_action_payload(action, params, echo)
        future: asyncio.Future[ActionResponseSchema] = asyncio.get_running_loop().create_future()
        self._pending[echo] = future
        try:
            await client.send_raw(payload)
            try:
                return await asyncio.wait_for(future, timeout=timeout)
            except TimeoutError as e:
                raise CustomException(msg=f"消息发送超时（{timeout:.0f}秒内未收到服务端响应，消息可能已发出）", code=RET.TIMEOUT.code) from e
        except ClientNotConnectedError as e:
            raise CustomException(msg="消息服务未连接，无法发送", code=RET.SERVICE_UNAVAILABLE.code) from e
        finally:
            self._pending.pop(echo, None)

    # ================================================= #
    # ******************* 消息记录 ********************* #
    # ================================================= #

    async def record_message(self, message: UnifiedMessage) -> None:
        """记录一条接收到的消息（内置落库处理器调用）"""
        if not settings.MESSAGE_WS_RECORD_ENABLED:
            return
        data = self._build_record_data(message, direction="recv")
        if data is None:
            return
        await self._save_record(data)

    def _build_record_data(self, message: UnifiedMessage, *, direction: str) -> MessageRecordCreateSchema | None:
        """统一消息 → 记录数据。

        心跳事件不入库（每 30 秒一条会迅速撑大记录表），仅在服务状态中体现。
        """
        if isinstance(message, (GroupMessage, PrivateMessage)):
            is_group = isinstance(message, GroupMessage)
            return MessageRecordCreateSchema(
                direction=direction,
                message_type=message.message_type,
                sub_type=message.sub_type,
                message_id=message.message_id or None,
                self_id=message.self_id or None,
                user_id=message.user_id or None,
                group_id=message.group_id if is_group else None,
                group_name=message.group_name if is_group else "",
                nickname=message.sender.nickname,
                card=message.sender.card,
                role=message.sender.role,
                raw_message=message.raw_message or message.plain_text,
                message=self.adapter.segments_to_dict(message.message),
                event_time=datetime.fromtimestamp(message.time) if message.time else None,
            )
        if isinstance(message, MetaEventMessage):
            return MessageRecordCreateSchema(
                direction=direction,
                message_type="meta",
                sub_type=message.sub_type or message.meta_event_type,
                self_id=message.self_id or None,
                raw_message=f"meta_event={message.meta_event_type} sub_type={message.sub_type}",
                event_time=datetime.fromtimestamp(message.time) if message.time else None,
            )
        if isinstance(message, NoticeMessage):
            return MessageRecordCreateSchema(
                direction=direction,
                message_type="notice",
                sub_type=(message.sub_type or message.notice_type)[:16],
                self_id=message.self_id or None,
                user_id=message.user_id or None,
                group_id=message.group_id or None,
                raw_message=f"notice_type={message.notice_type} sub_type={message.sub_type} operator_id={message.operator_id} user_id={message.user_id}",
                event_time=datetime.fromtimestamp(message.time) if message.time else None,
            )
        if isinstance(message, RequestMessage):
            return MessageRecordCreateSchema(
                direction=direction,
                message_type="request",
                sub_type=(message.sub_type or message.request_type)[:16],
                self_id=message.self_id or None,
                user_id=message.user_id or None,
                group_id=message.group_id or None,
                raw_message=f"request_type={message.request_type} sub_type={message.sub_type} comment={message.comment}",
                event_time=datetime.fromtimestamp(message.time) if message.time else None,
            )
        if isinstance(message, UnknownMessage):
            return MessageRecordCreateSchema(
                direction=direction,
                message_type="unknown",
                raw_message=str(message.raw)[:2000],
            )
        return None

    async def _record_outgoing(
        self,
        segments: list[dict[str, Any]],
        *,
        group_id: int | None,
        user_id: int | None,
        message_id: int | None,
    ) -> None:
        """记录发送成功的消息（失败仅告警，不影响发送结果）"""
        if not settings.MESSAGE_WS_RECORD_ENABLED:
            return
        try:
            raw_text = "".join(str(seg.get("data", {}).get("text", "")) for seg in segments if seg.get("type") == "text")
            data = MessageRecordCreateSchema(
                direction="send",
                message_type="group" if group_id else "private",
                sub_type="",
                message_id=message_id,
                self_id=self._self_id,
                user_id=user_id,
                group_id=group_id,
                message=segments,
                raw_message=raw_text,
            )
            await self._save_record(data)
        except Exception as e:
            logger.warning("发送消息落库失败: {}", e)

    @staticmethod
    async def _save_record(data: MessageRecordCreateSchema) -> None:
        """独立会话落库（后台任务无 HTTP 请求级事务，需自建会话）"""
        async with async_db_session() as session, session.begin():
            crud = MessageRecordCRUD(_SYSTEM_AUTH, session)
            await crud.create(data=data)

    @staticmethod
    async def page_records(
        auth: AuthSchema,
        db: AsyncSession,
        *,
        page_no: int,
        page_size: int,
        search: MessageRecordQueryParam | None = None,
        order_by: list[dict[str, str]] | None = None,
    ) -> PageResultSchema[MessageRecordOutSchema]:
        """分页查询消息记录（HTTP 管理接口使用，走请求级事务）"""
        crud = MessageRecordCRUD(auth, db)
        return await crud.page(
            offset=(page_no - 1) * page_size,
            limit=page_size,
            order_by=order_by or [{"id": "desc"}],
            search=search_to_dict(search, {}),
            out_schema=MessageRecordOutSchema,
        )

    # ================================================= #
    # ******************* 处理器扩展 ******************* #
    # ================================================= #

    def register_handler(self, message_type: str, handler: MessageHandlerFunc) -> None:
        """注册业务处理器（供外部扩展，如接入 AI 回复）。

        Args:
            message_type: 消息类型（group/private/heartbeat/meta/unknown）或 ``"*"`` 通配。
            handler: 处理函数，支持同步或 async；单个处理器异常不影响其他处理器。
        """
        self.dispatcher.register(message_type, handler)
        logger.info("已注册消息处理器: type={} handler={}", message_type, getattr(handler, "__name__", repr(handler)))

    def _register_builtin_handlers(self) -> None:
        """注册内置处理器（幂等）：落库 + 可选回显"""
        if self._builtin_registered:
            return
        if settings.MESSAGE_WS_RECORD_ENABLED:
            record_handler = create_record_handler(self)
            for message_type in ("group", "private", "meta", "notice", "request", "unknown"):
                self.dispatcher.register(message_type, record_handler)
        if settings.MESSAGE_WS_ECHO_ENABLED:
            echo_handler = create_echo_handler(self)
            self.dispatcher.register("group", echo_handler)
            self.dispatcher.register("private", echo_handler)
        self._builtin_registered = True
        logger.info("内置消息处理器注册完成: count={}", self.dispatcher.handler_count)

    # ================================================= #
    # ******************* 状态查询 ********************* #
    # ================================================= #

    @property
    def started(self) -> bool:
        return self._started

    @property
    def status(self) -> dict[str, Any]:
        """运行状态（controller 序列化为 WsStatusOutSchema）"""
        client = self.client
        return {
            "transport": settings.MESSAGE_TRANSPORT,
            "enabled": settings.MESSAGE_TRANSPORT == "qq_official" or settings.MESSAGE_WS_ENABLED,
            "started": self._started,
            "connected": bool(client and client.connected),
            "state": "listening" if self.official_adapter else (client.state.value if client else ConnectionState.DISCONNECTED.value),
            "url": mask_ws_url(client.url) if client else "",
            "self_id": self._self_id,
            "nickname": self._nickname,
            "heartbeat_interval": self._heartbeat_interval,
            "connected_at": client.connected_at if client else None,
            "last_event_time": self._last_event_at,
            "recv_count": self._recv_count,
            "send_count": self._send_count,
            "reconnect_count": client.reconnect_count if client else 0,
            "queue_size": self._queue.qsize(),
        }
