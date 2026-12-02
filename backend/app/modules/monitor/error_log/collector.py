"""错误日志收集器：注册 loguru ERROR sink，把后端运行期间的报错异步写入数据库。

设计要点：
- sink 同步执行（``enqueue=False``，避免 record 里的 traceback 对象被序列化队列丢弃），
  仅做轻量提取（含堆栈格式化）后经 ``loop.call_soon_threadsafe`` 跨线程投递纯数据；
- 后台 asyncio 任务消费队列、批量落库，不阻塞业务日志调用；
- 落库失败静默（不能再触发 ``logger.error``，否则会递归进入收集 sink）；
- 仅在应用启动（lifespan，数据库就绪后）注册；此前 ERROR 日志只进文件/控制台。
"""

import asyncio
import traceback
from typing import Any

from loguru import logger

# 单条堆栈最大保留字符数（超长截断，避免撑爆单行）
_MAX_TRACEBACK_CHARS = 8000
# 单条消息最大保留字符数
_MAX_MESSAGE_CHARS = 2000
# 收集队列上限（超出丢弃最新，避免内存无限增长）
_QUEUE_MAXSIZE = 5000


class ErrorLogCollector:
    """错误日志收集器（进程内单例）。"""

    _instance: "ErrorLogCollector | None" = None

    @classmethod
    def instance(cls) -> "ErrorLogCollector":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self) -> None:
        self._queue: asyncio.Queue | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._consumer_task: asyncio.Task | None = None
        self._sink_id: int | None = None

    # ── 生命周期 ──

    def start(self) -> None:
        """注册 sink 并启动后台消费任务（须在事件循环内、数据库就绪后调用；幂等）。"""
        if self._sink_id is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue(maxsize=_QUEUE_MAXSIZE)
        # 注意：必须 enqueue=False。loguru 的 enqueue 走序列化队列，record 里的
        # traceback 对象（含 frame）无法被 pickle，传递后 exception.traceback 变成 None，
        # 导致堆栈丢失。这里 sink 同步执行仅做轻量提取（含堆栈格式化）+ 跨线程投递，
        # 投递的是纯数据 dict，既保住了堆栈又不阻塞调用方（catch=True 兜底异常）。
        self._sink_id = logger.add(self._on_error, level="ERROR", enqueue=False, catch=True)
        self._consumer_task = self._loop.create_task(self._consume())
        logger.info("错误日志收集器已启动（ERROR 级日志将落库）")

    async def stop(self) -> None:
        """停止收集：注销 sink、取消消费任务。"""
        if self._sink_id is not None:
            try:
                logger.remove(self._sink_id)
            except ValueError:
                pass
            self._sink_id = None
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except asyncio.CancelledError:
                pass
            self._consumer_task = None
        self._queue = None
        self._loop = None

    # ── loguru sink（在调用 logger 的线程同步执行） ──

    def _on_error(self, message: Any) -> None:
        """loguru sink 回调：提取记录并跨线程投递到 asyncio 队列。"""
        item = self._extract(message)
        if item is None or self._loop is None or self._queue is None:
            return
        self._loop.call_soon_threadsafe(self._enqueue, item)

    def _enqueue(self, item: dict[str, Any]) -> None:
        try:
            self._queue.put_nowait(item)
        except asyncio.QueueFull:
            pass  # 队列已满：丢弃最新，避免内存增长

    @staticmethod
    def _extract(message: Any) -> dict[str, Any] | None:
        """从 loguru Message 提取错误字段。"""
        record = message.record
        try:
            level = record["level"].name
        except Exception:
            level = "ERROR"
        message_text = str(record.get("message") or "")[:_MAX_MESSAGE_CHARS]

        exc = record.get("exception")
        exception_type = ""
        tb_text = ""
        if exc is not None:
            etype = getattr(exc, "type", None)
            evalue = getattr(exc, "value", None)
            etb = getattr(exc, "traceback", None)
            if etype is not None:
                exception_type = etype.__name__
            if etype is not None and etb is not None:
                tb_text = "".join(traceback.format_exception(etype, evalue, etb))[:_MAX_TRACEBACK_CHARS]

        return {
            "level": level,
            "message": message_text,
            "exception_type": exception_type,
            "module": str(record.get("name") or "")[:128],
            "function": str(record.get("function") or "")[:128],
            "line": int(record.get("line") or 0),
            "traceback": tb_text,
        }

    # ── 后台消费 ──

    async def _consume(self) -> None:
        from .service import record_error

        while True:
            try:
                item = await self._queue.get()
            except asyncio.CancelledError:
                break
            try:
                await record_error(item)
            except Exception:
                pass  # 落库失败静默（record_error 内部已吞，这里兜底防递归）


collector = ErrorLogCollector.instance()
