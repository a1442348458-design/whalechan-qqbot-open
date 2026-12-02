"""群发插件的管理接口，沿用机器人管理权限与操作日志。"""

from typing import Annotated

from fastapi import APIRouter, File, Form, Security, UploadFile
from pydantic import BaseModel, Field

from app.common.enums import RET
from app.common.response import SuccessResponse
from app.core.base_schema import AuthSchema
from app.core.dependencies import AuthPermission
from app.core.exceptions import CustomException
from app.core.router_class import OperationLogRoute

from ..core.service import QqBotService
from .service import MAX_IMAGE_BYTES, MAX_IMAGES, MAX_TOTAL_BYTES

BroadcastRouter = APIRouter(route_class=OperationLogRoute, prefix="/broadcast", tags=["QQ机器人-群发消息"])


class BroadcastCreateSchema(BaseModel):
    text: str = Field(default="", max_length=4000)
    group_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=5000)
    interval: float = Field(default=1, ge=0.5, le=60)


def _plugin(*, require_enabled: bool = False):
    core = QqBotService.instance()
    plugin = core.plugins.get("group_broadcast")
    if not core.started or plugin is None or (require_enabled and not plugin.enabled):
        raise CustomException(msg="请先启动机器人并启用「群消息群发」插件", code=RET.BAD_REQUEST.code)
    return plugin.instance


@BroadcastRouter.get("/status", summary="最近一次群发任务")
async def status(auth: Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:query"]))]):
    return SuccessResponse(data=_plugin().status())


@BroadcastRouter.post("/start", summary="创建群发任务")
async def start(auth: Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:update"]))], data: BroadcastCreateSchema):
    job = await _plugin(require_enabled=True).start_broadcast(data.text, data.group_ids, data.interval)
    return SuccessResponse(data=job, msg="群发任务已开始")


@BroadcastRouter.post("/cancel", summary="取消群发任务")
async def cancel(auth: Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:update"]))]):
    plugin = _plugin()
    await plugin.cancel()
    return SuccessResponse(data=plugin.status(), msg="已停止后续发送")


@BroadcastRouter.post("/start-with-images", summary="创建图文群发任务")
async def start_with_images(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:update"]))],
    images: Annotated[list[UploadFile], File(description="图片，最多9张，单张5MB，总共10MB")],
    group_ids: Annotated[list[Annotated[int, Field(gt=0)]], Form(min_length=1, max_length=5000)],
    text: Annotated[str, Form(max_length=4000)] = "",
    interval: Annotated[float, Form(ge=0.5, le=60)] = 1,
):
    plugin = _plugin(require_enabled=True)
    if len(images) > MAX_IMAGES:
        raise CustomException(msg="图片不能超过9张")
    contents = []
    total = 0
    for image in images:
        content = await image.read(MAX_IMAGE_BYTES + 1)
        total += len(content)
        if len(content) > MAX_IMAGE_BYTES or total > MAX_TOTAL_BYTES:
            raise CustomException(msg="单张图片不能超过5MB，图片总大小不能超过10MB")
        contents.append(content)
    job = await plugin.start_broadcast(text, group_ids, interval, contents)
    return SuccessResponse(data=job, msg="图文群发任务已开始")
