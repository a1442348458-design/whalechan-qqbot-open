"""错误日志页 HTTP 接口：查询 / 详情 / 删除（挂载于 ``/api/v1/monitor/error_log``）。

接口总览：
- ``GET    /list``        分页查询错误日志
- ``GET    /detail/{id}`` 获取错误日志详情（含堆栈）
- ``DELETE /delete``      批量删除错误日志
"""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, Security
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema, PageResultSchema, PaginationQueryParam
from app.core.dependencies import AuthPermission, db_getter
from app.core.router_class import OperationLogRoute

from .schema import ErrorLogDetailOutSchema, ErrorLogOutSchema, ErrorLogQueryParam
from .service import ErrorLogService

ErrorLogRouter = APIRouter(route_class=OperationLogRoute, prefix="/error_log", tags=["错误日志"])

_PERM_QUERY = "module_monitor:error_log:query"
_PERM_DELETE = "module_monitor:error_log:delete"


@ErrorLogRouter.get("/list", summary="查询错误日志列表", response_model=ResponseSchema[PageResultSchema[ErrorLogOutSchema]])
async def get_error_log_list_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    page: Annotated[PaginationQueryParam, Depends()],
    search: Annotated[ErrorLogQueryParam, Query()],
) -> JSONResponse:
    result = await ErrorLogService(auth, db).page(
        page_no=page.page_no,
        page_size=page.page_size,
        search=search,
        order_by=page.order_by,
    )
    return SuccessResponse(data=result, msg="查询错误日志成功")


@ErrorLogRouter.get("/detail/{id}", summary="获取错误日志详情", response_model=ResponseSchema[ErrorLogDetailOutSchema])
async def get_error_log_detail_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    id: Annotated[int, Path(description="错误日志ID", ge=1)],
) -> JSONResponse:
    result = await ErrorLogService(auth, db).detail(id=id)
    return SuccessResponse(data=result, msg="获取错误日志详情成功")


@ErrorLogRouter.delete("/delete", summary="删除错误日志", response_model=ResponseSchema[None])
async def delete_error_log_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_DELETE]))],
    db: Annotated[AsyncSession, Depends(db_getter)],
    ids: Annotated[list[int], Body(description="ID列表")],
) -> JSONResponse:
    await ErrorLogService(auth, db).delete(ids=ids)
    return SuccessResponse(data=None, msg="删除错误日志成功")
