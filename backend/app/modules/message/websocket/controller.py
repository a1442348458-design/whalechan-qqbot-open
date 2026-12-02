"""消息模块 HTTP 管理接口。

职责边界：
- 提供状态查询、启停控制、发送消息、消息记录查询等管理接口；
- 所有连接管理完全委派给 service，controller 自身不接触 WebSocket。

启动方式二选一：
- 自动化：应用启动时由 lifespan 自动拉起（MESSAGE_WS_ENABLED=true）；
- 手动化：通过本接口 ``POST /message/ws/start`` 手动启动。
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Security
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema, PageResultSchema, PaginationQueryParam
from app.core.dependencies import AuthPermission, db_getter
from app.core.router_class import OperationLogRoute

from .crud import MessageRecordCRUD
from .schema import (
    MessageRecordOutSchema,
    MessageRecordQueryParam,
    WsSendImageSchema,
    WsSendReplySchema,
    WsSendResultOutSchema,
    WsSendSegmentsSchema,
    WsSendTextSchema,
    WsStatusOutSchema,
)
from .service import MessageWebSocketService

MessageWsRouter = APIRouter(route_class=OperationLogRoute, prefix="/ws", tags=["消息管理"])


# ================================================= #
# ******************* 状态与启停 ******************* #
# ================================================= #


@MessageWsRouter.get("/status", summary="查询消息服务状态", response_model=ResponseSchema[WsStatusOutSchema])
async def get_ws_status_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:query"]))],
) -> JSONResponse:
    result = WsStatusOutSchema.model_validate(MessageWebSocketService.instance().status)
    return SuccessResponse(data=result, msg="查询消息服务状态成功")


@MessageWsRouter.post("/start", summary="启动消息服务", response_model=ResponseSchema[WsStatusOutSchema])
async def start_ws_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:update"]))],
) -> JSONResponse:
    service = MessageWebSocketService.instance()
    started = await service.start()
    if not started:
        return SuccessResponse(
            data=WsStatusOutSchema.model_validate(service.status),
            msg="消息服务未启动，请检查当前接入方式的配置",
        )
    return SuccessResponse(data=WsStatusOutSchema.model_validate(service.status), msg="消息服务已启动")


@MessageWsRouter.post("/stop", summary="停止消息服务", response_model=ResponseSchema[WsStatusOutSchema])
async def stop_ws_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:update"]))],
) -> JSONResponse:
    service = MessageWebSocketService.instance()
    await service.stop()
    return SuccessResponse(data=WsStatusOutSchema.model_validate(service.status), msg="消息服务已停止")


# ================================================= #
# ******************* 发送消息 ********************* #
# ================================================= #


@MessageWsRouter.post("/send/text", summary="发送文本消息", response_model=ResponseSchema[WsSendResultOutSchema])
async def send_text_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:update"]))],
    data: Annotated[WsSendTextSchema, Body(description="文本发送参数")],
) -> JSONResponse:
    service = MessageWebSocketService.instance()
    response = await service.send_text(
        data.text,
        group_id=data.group_id,
        user_id=data.user_id,
        reply_to=data.reply_to,
    )
    result = WsSendResultOutSchema(message_id=response.sent_message_id, echo=response.echo)
    return SuccessResponse(data=result, msg="发送文本消息成功")


@MessageWsRouter.post("/send/image", summary="发送图片消息", response_model=ResponseSchema[WsSendResultOutSchema])
async def send_image_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:update"]))],
    data: Annotated[WsSendImageSchema, Body(description="图片发送参数")],
) -> JSONResponse:
    service = MessageWebSocketService.instance()
    response = await service.send_image(
        file=data.file,
        base64_data=data.base64_data,
        group_id=data.group_id,
        user_id=data.user_id,
    )
    result = WsSendResultOutSchema(message_id=response.sent_message_id, echo=response.echo)
    return SuccessResponse(data=result, msg="发送图片消息成功")


@MessageWsRouter.post("/send/reply", summary="回复消息（引用）", response_model=ResponseSchema[WsSendResultOutSchema])
async def send_reply_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:update"]))],
    data: Annotated[WsSendReplySchema, Body(description="回复参数")],
) -> JSONResponse:
    service = MessageWebSocketService.instance()
    response = await service.send_reply(
        data.message_id,
        data.text,
        group_id=data.group_id,
        user_id=data.user_id,
    )
    result = WsSendResultOutSchema(message_id=response.sent_message_id, echo=response.echo)
    return SuccessResponse(data=result, msg="回复消息成功")


@MessageWsRouter.post("/send/segments", summary="发送自定义消息段（文本+图片混排）", response_model=ResponseSchema[WsSendResultOutSchema])
async def send_segments_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:update"]))],
    data: Annotated[WsSendSegmentsSchema, Body(description="消息段发送参数")],
) -> JSONResponse:
    """发送任意消息段数组：文本与图片可组合发送在同一条消息里。

    示例请求体：
    ``{"group_id": 123456, "segments": [{"type": "text", "data": {"text": "看这张图："}}, {"type": "image", "data": {"file": "base64://..."}}]}``
    """
    service = MessageWebSocketService.instance()
    segments = service.adapter.normalize_segments(data.segments)
    if data.reply_to:
        segments.insert(0, service.adapter.build_reply_segment(data.reply_to))
    response = await service.send_segments(segments, group_id=data.group_id, user_id=data.user_id)
    result = WsSendResultOutSchema(message_id=response.sent_message_id, echo=response.echo)
    return SuccessResponse(data=result, msg="发送消息成功")


# ================================================= #
# ******************* 消息记录 ********************* #
# ================================================= #


@MessageWsRouter.get("/record/list", summary="查询消息记录", response_model=ResponseSchema[PageResultSchema[MessageRecordOutSchema]])
async def get_record_list_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:query"]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    page: Annotated[PaginationQueryParam, Depends()],
    search: Annotated[MessageRecordQueryParam, Query()],
) -> JSONResponse:
    result = await MessageWebSocketService.page_records(
        auth,
        db,
        page_no=page.page_no,
        page_size=page.page_size,
        search=search,
        order_by=page.order_by,
    )
    return SuccessResponse(data=result, msg="查询消息记录成功")


@MessageWsRouter.delete("/record/delete", summary="删除消息记录", response_model=ResponseSchema[None])
async def delete_record_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission(["module_message:ws:delete"]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    ids: Annotated[list[int], Body(description="记录ID列表")],
) -> JSONResponse:
    crud = MessageRecordCRUD(auth, db)
    await crud.delete(ids=ids)
    return SuccessResponse(data=None, msg="删除消息记录成功")
