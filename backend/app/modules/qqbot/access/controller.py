"""系统黑名单 / 插件名单页 HTTP 接口（挂载于 ``/api/v1/qqbot/access``）。

接口总览：
- ``GET    /list``    查询访问名单（插件级黑/白名单 + 系统级黑名单，scope 区分）
- ``POST   /create``  添加名单（群/人分开，插件级或系统级）
- ``DELETE /delete``  批量删除名单
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Security
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema, PageResultSchema, PaginationQueryParam
from app.core.dependencies import AuthPermission, db_getter
from app.core.router_class import OperationLogRoute

from .schema import AccessRuleCreateSchema, AccessRuleOutSchema, AccessRuleQueryParam
from .service import AccessService

AccessRouter = APIRouter(route_class=OperationLogRoute, prefix="/access", tags=["QQ机器人-访问名单"])

_PERM_QUERY = "module_qqbot:bot:query"
_PERM_UPDATE = "module_qqbot:bot:update"


@AccessRouter.get("/list", summary="查询访问名单", response_model=ResponseSchema[PageResultSchema[AccessRuleOutSchema]])
async def get_access_list_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    page: Annotated[PaginationQueryParam, Depends()],
    search: Annotated[AccessRuleQueryParam, Query()],
) -> JSONResponse:
    result = await AccessService.instance().page_access_rules(
        auth,
        db,
        page_no=page.page_no,
        page_size=page.page_size,
        search=search,
        order_by=page.order_by,
    )
    return SuccessResponse(data=result, msg="查询访问名单成功")


@AccessRouter.post("/create", summary="添加名单（群/人，插件级或系统级）", response_model=ResponseSchema[AccessRuleOutSchema])
async def create_access_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[AccessRuleCreateSchema, Body(description="名单参数")],
) -> JSONResponse:
    rule = await AccessService.instance().create_access_rule(data)
    result = AccessRuleOutSchema.model_validate(rule)
    return SuccessResponse(data=result, msg="名单已添加")


@AccessRouter.delete("/delete", summary="删除名单（批量）", response_model=ResponseSchema[None])
async def delete_access_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    ids: Annotated[list[int], Body(description="名单ID列表")],
) -> JSONResponse:
    await AccessService.instance().delete_access_rules(ids)
    return SuccessResponse(data=None, msg="名单已删除")
