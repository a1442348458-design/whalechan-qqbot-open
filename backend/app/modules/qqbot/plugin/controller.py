"""插件列表页 HTTP 接口：插件开关 / 热重载 / 卸载（挂载于 ``/api/v1/qqbot/plugin``）。

接口总览：
- ``GET  /list``                插件列表（命令 / AI 工具 / 开关状态）
- ``PUT  /{name}/state``        开关插件（启用、是否作为 AI 工具、名单模式）
- ``POST /reload``              热重载全部插件（新增/删除/修改目录均生效）
- ``POST /{name}/reload``       热重载单个插件（已卸载的会从磁盘重新加载）
- ``POST /{name}/unload``       热卸载插件（从运行时移除，仍列在列表中可恢复）
"""

from typing import Annotated

from fastapi import APIRouter, Body, Path, Security
from fastapi.responses import JSONResponse

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema
from app.core.dependencies import AuthPermission
from app.core.router_class import OperationLogRoute

from .schema import PluginOutSchema, PluginReloadOutSchema, PluginStateUpdateSchema
from .service import PluginService

PluginRouter = APIRouter(route_class=OperationLogRoute, prefix="/plugin", tags=["QQ机器人-插件"])

_PERM_QUERY = "module_qqbot:bot:query"
_PERM_UPDATE = "module_qqbot:bot:update"


@PluginRouter.get("/list", summary="查询插件列表", response_model=ResponseSchema[list[PluginOutSchema]])
async def get_plugin_list_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
) -> JSONResponse:
    rows = [PluginOutSchema.model_validate(item) for item in PluginService.instance().list_plugins()]
    return SuccessResponse(data=rows, msg="查询插件列表成功")


@PluginRouter.put("/{name}/state", summary="更新插件状态（启用/作为AI工具/名单模式）", response_model=ResponseSchema[None])
async def update_plugin_state_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    name: Annotated[str, Path(description="插件名")],
    data: Annotated[PluginStateUpdateSchema, Body(description="状态参数")],
) -> JSONResponse:
    await PluginService.instance().update_plugin_state(name, enabled=data.enabled, as_tool=data.as_tool, scope_mode=data.scope_mode)
    return SuccessResponse(data=None, msg="插件状态已更新")


@PluginRouter.post("/reload", summary="热重载全部插件", response_model=ResponseSchema[PluginReloadOutSchema])
async def reload_all_plugins_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
) -> JSONResponse:
    report = await PluginService.instance().reload_all_plugins()
    result = PluginReloadOutSchema.model_validate(report)
    return SuccessResponse(data=result, msg="插件已全量热重载")


@PluginRouter.post("/{name}/reload", summary="热重载单个插件", response_model=ResponseSchema[None])
async def reload_plugin_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    name: Annotated[str, Path(description="插件名")],
) -> JSONResponse:
    await PluginService.instance().reload_plugin(name)
    return SuccessResponse(data=None, msg="插件已热重载")


@PluginRouter.post("/{name}/unload", summary="热卸载插件", response_model=ResponseSchema[None])
async def unload_plugin_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    name: Annotated[str, Path(description="插件名")],
) -> JSONResponse:
    await PluginService.instance().unload_plugin(name)
    return SuccessResponse(data=None, msg="插件已卸载")
