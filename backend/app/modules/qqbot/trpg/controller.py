"""TRPG 剧本管理页 HTTP 接口（挂载于 ``/api/v1/qqbot/trpg``）。

接口总览：
- ``GET    /scenario/list``    分页查询剧本
- ``POST   /scenario``         新增剧本
- ``PUT    /scenario/{id}``    修改剧本
- ``DELETE /scenario/delete``  批量删除剧本
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, Security
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema, PageResultSchema, PaginationQueryParam
from app.core.dependencies import AuthPermission, db_getter
from app.core.router_class import OperationLogRoute

from .schema import ScenarioCreateSchema, ScenarioOutSchema, ScenarioQueryParam, ScenarioUpdateSchema
from .service import ScenarioService

TrpgRouter = APIRouter(route_class=OperationLogRoute, prefix="/trpg", tags=["QQ机器人-TRPG剧本"])

_PERM_QUERY = "module_qqbot:bot:query"
_PERM_UPDATE = "module_qqbot:bot:update"


@TrpgRouter.get("/scenario/list", summary="查询TRPG剧本", response_model=ResponseSchema[PageResultSchema[ScenarioOutSchema]])
async def list_scenario_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    page: Annotated[PaginationQueryParam, Depends()],
    search: Annotated[ScenarioQueryParam, Query()],
) -> JSONResponse:
    result = await ScenarioService(auth, db).page(
        page_no=page.page_no,
        page_size=page.page_size,
        search=search,
        order_by=page.order_by,
    )
    return SuccessResponse(data=result, msg="查询剧本成功")


@TrpgRouter.post("/scenario", summary="新增TRPG剧本", response_model=ResponseSchema[int])
async def create_scenario_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    data: Annotated[ScenarioCreateSchema, Body(description="剧本参数")],
) -> JSONResponse:
    obj = await ScenarioService(auth, db).create(data)
    return SuccessResponse(data=obj.id, msg="剧本已创建")


@TrpgRouter.put("/scenario/{id}", summary="修改TRPG剧本", response_model=ResponseSchema[None])
async def update_scenario_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    id: Annotated[int, Path(description="剧本ID", ge=1)],
    data: Annotated[ScenarioUpdateSchema, Body(description="剧本参数")],
) -> JSONResponse:
    await ScenarioService(auth, db).update(id, data)
    return SuccessResponse(data=None, msg="剧本已更新")


@TrpgRouter.delete("/scenario/delete", summary="删除TRPG剧本", response_model=ResponseSchema[None])
async def delete_scenario_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    ids: Annotated[list[int], Body(description="剧本ID列表")],
) -> JSONResponse:
    await ScenarioService(auth, db).delete(ids)
    return SuccessResponse(data=None, msg="剧本已删除")
