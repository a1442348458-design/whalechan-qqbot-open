"""定时订阅页 HTTP 接口：订阅查询 / 启停 / 删除 / 立即执行（挂载于 ``/api/v1/qqbot/subscription``）。

接口总览：
- ``GET    /overview``    分页查询订阅总览（合并群日报/周报）
- ``GET    /list``        分页查询订阅
- ``PUT    /{id}/state``  启用 / 停用订阅
- ``DELETE /delete``      批量删除订阅
- ``POST   /{id}/run``    立即执行一次订阅
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, Security
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema, PageResultSchema, PaginationQueryParam
from app.core.dependencies import AuthPermission, db_getter
from app.core.router_class import OperationLogRoute

from .schema import SubscriptionOutSchema, SubscriptionQueryParam, SubscriptionReportSummary, SubscriptionRunOutSchema, SubscriptionStateUpdateSchema
from .service import SubscriptionService

SubscriptionRouter = APIRouter(route_class=OperationLogRoute, prefix="/subscription", tags=["QQ机器人-定时订阅"])

_PERM_QUERY = "module_qqbot:bot:query"
_PERM_UPDATE = "module_qqbot:bot:update"


@SubscriptionRouter.get(
    "/overview", summary="查询定时订阅总览", response_model=ResponseSchema[PageResultSchema[SubscriptionReportSummary | SubscriptionOutSchema]]
)
async def get_subscription_overview_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    page: Annotated[PaginationQueryParam, Depends()],
    search: Annotated[SubscriptionQueryParam, Query()],
) -> JSONResponse:
    result = await SubscriptionService.instance().page_subscription_overview(
        auth, db, page_no=page.page_no, page_size=page.page_size, search=search
    )
    return SuccessResponse(data=result, msg="查询定时订阅总览成功")


@SubscriptionRouter.get("/list", summary="查询定时订阅", response_model=ResponseSchema[PageResultSchema[SubscriptionOutSchema]])
async def get_subscription_list_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    page: Annotated[PaginationQueryParam, Depends()],
    search: Annotated[SubscriptionQueryParam, Query()],
) -> JSONResponse:
    result = await SubscriptionService.instance().page_subscriptions(
        auth,
        db,
        page_no=page.page_no,
        page_size=page.page_size,
        search=search,
        order_by=page.order_by,
    )
    return SuccessResponse(data=result, msg="查询定时订阅成功")


@SubscriptionRouter.put("/{id}/state", summary="启用/停用定时订阅", response_model=ResponseSchema[None])
async def update_subscription_state_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    id: Annotated[int, Path(description="订阅ID", ge=1)],
    data: Annotated[SubscriptionStateUpdateSchema, Body(description="状态参数")],
) -> JSONResponse:
    await SubscriptionService.instance().set_subscription_state(id, data.enabled)
    return SuccessResponse(data=None, msg="订阅状态已更新")


@SubscriptionRouter.delete("/delete", summary="删除定时订阅", response_model=ResponseSchema[None])
async def delete_subscription_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    ids: Annotated[list[int], Body(description="订阅ID列表")],
) -> JSONResponse:
    await SubscriptionService.instance().delete_subscriptions(ids)
    return SuccessResponse(data=None, msg="删除定时订阅成功")


@SubscriptionRouter.post("/{id}/run", summary="立即执行一次订阅", response_model=ResponseSchema[SubscriptionRunOutSchema])
async def run_subscription_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    id: Annotated[int, Path(description="订阅ID", ge=1)],
) -> JSONResponse:
    summary = await SubscriptionService.instance().execute_subscription(id)
    failed = summary.startswith("执行失败")
    result = SubscriptionRunOutSchema(ok=not failed, reply=summary, error=summary if failed else "")
    return SuccessResponse(data=result, msg="订阅已执行")
