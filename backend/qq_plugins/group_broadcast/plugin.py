"""管理端群发任务：串行发送，失败继续，不向普通群成员或 AI 暴露群发入口。"""

import asyncio
from copy import deepcopy
from typing import Any
from uuid import uuid4

from app.common.enums import RET
from app.core.exceptions import CustomException
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.broadcast.service import prepare_message
from app.modules.qqbot.core.base import QQPlugin


class GroupBroadcastPlugin(QQPlugin):
    def __init__(self, meta, context) -> None:
        super().__init__(meta, context)
        self._task: asyncio.Task | None = None
        # ponytail: 仅保留本进程最后一次任务；需要跨重启恢复时再落库。
        self._job: dict[str, Any] | None = None
        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()

    def status(self) -> dict[str, Any] | None:
        return deepcopy(self._job)

    async def start_broadcast(self, text: str, group_ids: list[int], interval: float, images: list[bytes] | None = None) -> dict[str, Any]:
        async with self._lock:
            if self._task and not self._task.done():
                raise CustomException(msg="已有群发任务正在执行，请等待或取消", code=RET.BAD_REQUEST.code)
            text = text.strip()
            if not 0.5 <= interval <= 60:
                raise CustomException(msg="发送间隔须为0.5–60秒", code=RET.BAD_REQUEST.code)
            segments = prepare_message(text, images or [])
            groups = {int(g["group_id"]): g for g in await self.context.host.get_group_list()}
            targets = list(dict.fromkeys(group_ids))
            if not targets or any(gid not in groups for gid in targets):
                raise CustomException(msg="群列表已变化或未选择群，请刷新后重试", code=RET.BAD_REQUEST.code)
            self._job = {
                "id": uuid4().hex,
                "state": "running",
                "text": text,
                "image_count": len(images or []),
                "total": len(targets),
                "completed": 0,
                "success": 0,
                "failed": 0,
                "results": [{"group_id": gid, "group_name": groups[gid].get("group_name", ""), "state": "pending", "error": ""} for gid in targets],
            }
            self._stop.clear()
            self._task = asyncio.create_task(self._run(interval, segments if images else None))
            return self.status()

    async def _run(self, interval: float, segments: list[dict] | None = None) -> None:
        job = self._job
        try:
            for index, row in enumerate(job["results"]):
                if index:
                    try:
                        await asyncio.wait_for(self._stop.wait(), timeout=interval)
                    except TimeoutError:
                        pass
                manager = getattr(self.context.host, "plugins", None)
                loaded = manager.get(self.meta.name) if manager else None
                if self._stop.is_set() or (manager and (loaded is None or not loaded.enabled)):
                    job["state"] = "cancelled"
                    break
                try:
                    access = AccessService.instance()
                    if access.is_globally_blocked(group_id=row["group_id"]) or not access.check_plugin_allowed(self.meta.name, group_id=row["group_id"]):
                        raise CustomException(msg="该群被访问名单拦截")
                    if segments:
                        await self.context.send_segments(segments, group_id=row["group_id"])
                    else:
                        await self.context.send_text(job["text"], group_id=row["group_id"])
                    row["state"] = "success"
                    job["success"] += 1
                except Exception as exc:
                    row["state"] = "failed"
                    row["error"] = str(exc)
                    job["failed"] += 1
                job["completed"] += 1
            if job["state"] == "running":
                job["state"] = "completed"
        except asyncio.CancelledError:
            job["state"] = "cancelled"
            raise
        finally:
            for row in job["results"]:
                if row["state"] == "pending":
                    row["state"] = "cancelled"

    async def cancel(self) -> None:
        if self._task and not self._task.done():
            # 等待当前发送返回后停止，避免把已送达的消息误记为取消。
            self._stop.set()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def on_unload(self) -> None:
        await self.cancel()
