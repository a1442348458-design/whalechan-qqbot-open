"""WebSocket 客户端（纯连接层）。

职责边界：
- 只负责：建立连接、断线重连（指数退避）、链路存活检测（静默超时）、收发原始数据；
- 不负责：解析业务含义、操作数据库、执行任何业务规则。

收到的原始数据通过 ``on_message`` 回调上抛给编排层（service），
连接层自身不理解数据内容。
"""

import asyncio
import contextlib
import random
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from enum import Enum
from urllib.parse import quote

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from app.core.logger import logger


class ConnectionState(str, Enum):
    """连接状态"""

    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    CLOSING = "closing"


class ClientNotConnectedError(RuntimeError):
    """连接未就绪时尝试发送数据"""


def build_ws_url(base_url: str, access_token: str = "") -> str:
    """拼接最终连接地址：``access_token`` 以查询参数形式追加。

    Args:
        base_url: 服务端地址，如 ``ws://127.0.0.1:3001``（可自带查询参数）。
        access_token: 访问令牌；为空时不追加。

    Returns:
        完整的 WebSocket 连接地址。
    """
    url = (base_url or "").strip()
    if not url or not access_token:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}access_token={quote(access_token, safe='')}"


def mask_ws_url(url: str) -> str:
    """脱敏连接地址中的令牌，日志与接口展示使用"""
    return re.sub(r"(access_token=)[^&]+", r"\1***", url or "", flags=re.IGNORECASE)


class WebSocketClient:
    """自动重连的 WebSocket 客户端。

    所有收到的数据通过 ``on_message(text)`` 异步回调上抛；
    回调以独立任务调度，杜绝业务处理阻塞接收循环。
    """

    def __init__(
        self,
        url: str,
        on_message: Callable[[str], Awaitable[None]],
        *,
        reconnect_interval: float = 5.0,
        reconnect_max_interval: float = 60.0,
        silence_timeout: float = 90.0,
        open_timeout: float = 15.0,
        ping_interval: float = 20.0,
        ping_timeout: float = 20.0,
        max_size: int = 16 * 1024 * 1024,
        max_queue: int = 64,
    ) -> None:
        """初始化客户端。

        Args:
            url: 完整连接地址（含令牌查询参数）。
            on_message: 收到文本帧后的异步回调（由上层编排）。
            reconnect_interval: 重连基础间隔（秒），指数退避起点。
            reconnect_max_interval: 重连最大间隔（秒）。
            silence_timeout: 链路静默超时（秒）：超过该时长未收到任何数据即判定失效并重连。
            open_timeout: 建立连接超时（秒）。
            ping_interval: WebSocket 协议层 ping 间隔（秒）。
            ping_timeout: WebSocket 协议层 pong 等待超时（秒）。
            max_size: 单帧最大字节数（接收侧限制）。
            max_queue: 接收队列深度（防备瞬间消息洪峰）。
        """
        self.url = url
        self._on_message = on_message
        self._reconnect_interval = max(1.0, reconnect_interval)
        self._reconnect_max_interval = max(self._reconnect_interval, reconnect_max_interval)
        self._silence_timeout = max(30.0, silence_timeout)
        self._open_timeout = open_timeout
        self._ping_interval = ping_interval
        self._ping_timeout = ping_timeout
        self._max_size = max_size
        self._max_queue = max_queue

        self._state = ConnectionState.DISCONNECTED
        self._conn: ClientConnection | None = None
        self._run_task: asyncio.Task | None = None
        self._emit_tasks: set[asyncio.Task] = set()
        self._stop_requested = False

        # 链路观测
        self._last_recv_monotonic = 0.0
        self.connected_at: datetime | None = None
        self.reconnect_count = 0

    # ── 状态 ──────────────────────────────────────────────────────────

    @property
    def state(self) -> ConnectionState:
        return self._state

    @property
    def connected(self) -> bool:
        return self._state == ConnectionState.CONNECTED and self._conn is not None

    @property
    def last_recv_at(self) -> datetime | None:
        """最近一次收到数据的时间（本地时钟）"""
        if not self._last_recv_monotonic:
            return None
        offset = time.monotonic() - self._last_recv_monotonic
        return datetime.now() - timedelta(seconds=offset)

    # ── 生命周期 ──────────────────────────────────────────────────────

    async def start(self) -> None:
        """启动后台连接循环（幂等：已在运行时不重复启动）"""
        if self._run_task is not None and not self._run_task.done():
            logger.debug("WebSocket 客户端已在运行，跳过重复启动")
            return
        if not self.url:
            raise ValueError("WebSocket 连接地址为空，请检查配置 MESSAGE_WS_URL")
        self._stop_requested = False
        self._run_task = asyncio.create_task(self._run_forever(), name="message-ws-client")
        logger.info("消息 WebSocket 客户端已启动: {}", mask_ws_url(self.url))

    async def stop(self) -> None:
        """停止客户端：关闭连接、终止重连循环（幂等）"""
        self._stop_requested = True
        self._state = ConnectionState.CLOSING

        conn = self._conn
        self._conn = None
        if conn is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(conn.close(), timeout=5)

        run_task = self._run_task
        self._run_task = None
        if run_task is not None and not run_task.done():
            run_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await run_task

        # 等待在途回调收尾，避免停止过程中半途写入
        if self._emit_tasks:
            done, pending = await asyncio.wait(set(self._emit_tasks), timeout=3)
            for task in pending:
                task.cancel()

        self._state = ConnectionState.DISCONNECTED
        logger.info("消息 WebSocket 客户端已停止")

    # ── 发送 ──────────────────────────────────────────────────────────

    async def send_raw(self, text: str) -> None:
        """发送原始文本帧。

        Args:
            text: 完整报文（JSON 字符串）。

        Raises:
            ClientNotConnectedError: 当前未连接。
            ConnectionClosed: 发送瞬间链路断开。
        """
        conn = self._conn
        if conn is None or self._state != ConnectionState.CONNECTED:
            raise ClientNotConnectedError("WebSocket 尚未连接，无法发送数据")
        await conn.send(text)

    # ── 内部：连接与重连循环 ──────────────────────────────────────────

    async def _run_forever(self) -> None:
        """连接 → 接收 → 断开 → 退避重连 的主循环"""
        attempt = 0
        while not self._stop_requested:
            self._state = ConnectionState.CONNECTING if attempt == 0 else ConnectionState.RECONNECTING
            conn = await self._try_connect()

            if conn is not None:
                attempt = 0
                await self._recv_loop(conn)

            if self._stop_requested:
                break

            attempt += 1
            self.reconnect_count += 1
            delay = self._backoff_delay(attempt)
            self._state = ConnectionState.RECONNECTING
            logger.info("消息链路将在 {:.1f} 秒后重连（第 {} 次）", delay, attempt)
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                break

        self._state = ConnectionState.DISCONNECTED

    async def _try_connect(self) -> ClientConnection | None:
        """尝试建立连接；失败返回 None（由主循环决定重试）"""
        try:
            conn = await connect(
                self.url,
                open_timeout=self._open_timeout,
                ping_interval=self._ping_interval,
                ping_timeout=self._ping_timeout,
                max_size=self._max_size,
                max_queue=self._max_queue,
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("建立 WebSocket 连接失败: {} | {}", mask_ws_url(self.url), e)
            return None

        self._conn = conn
        self._state = ConnectionState.CONNECTED
        self.connected_at = datetime.now()
        self._last_recv_monotonic = time.monotonic()
        logger.info("消息 WebSocket 已连接: {}", mask_ws_url(self.url))
        return conn

    async def _recv_loop(self, conn: ClientConnection) -> None:
        """接收循环：读取原始帧并调度回调；退出后触发重连"""
        watchdog = asyncio.create_task(self._watchdog(conn), name="message-ws-watchdog")
        try:
            async for raw in conn:
                self._last_recv_monotonic = time.monotonic()
                text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
                task = asyncio.create_task(self._emit(text))
                self._emit_tasks.add(task)
                task.add_done_callback(self._emit_tasks.discard)
        except asyncio.CancelledError:
            raise
        except ConnectionClosed as e:
            logger.info("消息链路已断开: code={} reason={}", e.code, (e.reason or "")[:120])
        except Exception as e:
            logger.warning("接收循环异常退出: {}", e)
        finally:
            watchdog.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await watchdog
            self._conn = None
            self._state = ConnectionState.DISCONNECTED

    async def _watchdog(self, conn: ClientConnection) -> None:
        """静默检测：超过 ``silence_timeout`` 未收到任何数据则主动断开触发重连。

        服务端心跳（30 秒间隔）正常情况下会持续刷新接收时间；
        长时间静默意味着半开连接（网络中断但 TCP 未感知），必须主动断开。
        """
        check_interval = max(5.0, min(30.0, self._silence_timeout / 3))
        try:
            while True:
                await asyncio.sleep(check_interval)
                silence = time.monotonic() - self._last_recv_monotonic
                if silence > self._silence_timeout:
                    logger.warning(
                        "消息链路静默 {:.0f} 秒（超时 {} 秒），主动断开以触发重连",
                        silence,
                        self._silence_timeout,
                    )
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(conn.close(), timeout=5)
                    return
        except asyncio.CancelledError:
            raise

    def _backoff_delay(self, attempt: int) -> float:
        """指数退避 + 随机抖动（避免多实例同时重连打爆服务端）"""
        base = min(self._reconnect_max_interval, self._reconnect_interval * (2 ** (attempt - 1)))
        return base * (0.5 + random.random() * 0.5)

    async def _emit(self, text: str) -> None:
        """安全执行回调：业务异常不允许影响连接层"""
        try:
            await self._on_message(text)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.exception("消息回调处理异常: {}", e)
