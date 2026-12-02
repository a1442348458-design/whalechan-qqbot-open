"""机器人管理页 HTTP 接口：模块状态查询 / AI 聊天配置 / 连通性测试。

接口总览（挂载于 ``/api/v1/qqbot``）：
- ``GET  /status``      模块与插件总览
- ``GET  /ai/config``   读取 AI 配置（令牌脱敏）
- ``PUT  /ai/config``   保存 AI 配置（模型 / 接口 / 令牌 / 提示词）
- ``POST /ai/test``     测试 AI 连通性
"""

from typing import Annotated

from fastapi import APIRouter, Body, Path, Security
from fastapi.responses import JSONResponse

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema
from app.core.dependencies import AuthPermission
from app.core.router_class import OperationLogRoute

from ..core.ai_chat import AiChatError
from .image_edit import get_image_edit_config, save_image_edit_config
from .schema import (
    AiTestOutSchema,
    AiTestSchema,
    ImageEditConfigOutSchema,
    ImageEditConfigUpdateSchema,
    PersonaCreateSchema,
    PersonaOutSchema,
    PersonaUpdateSchema,
    QqBotAiConfigOutSchema,
    QqBotAiConfigUpdateSchema,
    QqBotGroupOutSchema,
    QqBotStatusOutSchema,
)
from .service import BotService

BotRouter = APIRouter(route_class=OperationLogRoute, tags=["QQ机器人"])

_PERM_QUERY = "module_qqbot:bot:query"
_PERM_UPDATE = "module_qqbot:bot:update"


@BotRouter.get("/image-edit/config", summary="读取图生图配置", response_model=ResponseSchema[ImageEditConfigOutSchema])
async def get_image_edit_config_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
) -> JSONResponse:
    return SuccessResponse(data=await get_image_edit_config(), msg="读取图生图配置成功")


@BotRouter.put("/image-edit/config", summary="保存图生图配置", response_model=ResponseSchema[ImageEditConfigOutSchema])
async def save_image_edit_config_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[ImageEditConfigUpdateSchema, Body(description="API Key 留空时保留现有令牌")],
) -> JSONResponse:
    return SuccessResponse(data=await save_image_edit_config(data), msg="图生图配置已保存")


@BotRouter.get("/status", summary="查询QQ机器人状态", response_model=ResponseSchema[QqBotStatusOutSchema])
async def get_status_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
) -> JSONResponse:
    result = QqBotStatusOutSchema.model_validate(await BotService.instance().get_status())
    return SuccessResponse(data=result, msg="查询QQ机器人状态成功")


@BotRouter.get("/ai/config", summary="读取AI配置", response_model=ResponseSchema[QqBotAiConfigOutSchema])
async def get_ai_config_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
) -> JSONResponse:
    result = QqBotAiConfigOutSchema.model_validate(await BotService.instance().get_ai_config_for_api())
    return SuccessResponse(data=result, msg="读取AI配置成功")


@BotRouter.put("/ai/config", summary="保存AI配置", response_model=ResponseSchema[None])
async def save_ai_config_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[QqBotAiConfigUpdateSchema, Body(description="AI配置参数（api_key 传空表示保持不变）")],
) -> JSONResponse:
    await BotService.instance().save_ai_config(data)
    return SuccessResponse(data=None, msg="AI配置已保存")


@BotRouter.post("/ai/test", summary="测试AI连通性", response_model=ResponseSchema[AiTestOutSchema])
async def test_ai_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[AiTestSchema, Body(description="测试参数")],
) -> JSONResponse:
    try:
        reply = await BotService.instance().test_ai(data.message, data.profile_id)
        result = AiTestOutSchema(ok=True, reply=reply)
    except AiChatError as e:
        result = AiTestOutSchema(ok=False, error=str(e))
    return SuccessResponse(data=result, msg="AI连通性测试完成")


# ================================================= #
# ******************* AI 人格预设 ****************** #
# ================================================= #


@BotRouter.get("/persona/list", summary="人格预设列表", response_model=ResponseSchema[list[PersonaOutSchema]])
async def list_persona_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
) -> JSONResponse:
    result = [PersonaOutSchema.model_validate(p) for p in await BotService.instance().list_personas()]
    return SuccessResponse(data=result, msg="查询人格预设成功")


@BotRouter.post("/persona", summary="创建人格预设", response_model=ResponseSchema[int])
async def create_persona_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[PersonaCreateSchema, Body(description="人格参数")],
) -> JSONResponse:
    persona_id = await BotService.instance().create_persona(data)
    return SuccessResponse(data=persona_id, msg="人格已创建")


@BotRouter.put("/persona/{id}", summary="修改人格预设", response_model=ResponseSchema[None])
async def update_persona_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    id: Annotated[int, Path(description="人格ID", ge=1)],
    data: Annotated[PersonaUpdateSchema, Body(description="人格参数")],
) -> JSONResponse:
    await BotService.instance().update_persona(id, data)
    return SuccessResponse(data=None, msg="人格已修改")


@BotRouter.put("/persona/{id}/activate", summary="启用人格预设", response_model=ResponseSchema[None])
async def activate_persona_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    id: Annotated[int, Path(description="人格ID", ge=1)],
) -> JSONResponse:
    await BotService.instance().activate_persona(id)
    return SuccessResponse(data=None, msg="已启用该人格")


@BotRouter.delete("/persona/{id}", summary="删除人格预设", response_model=ResponseSchema[None])
async def delete_persona_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    id: Annotated[int, Path(description="人格ID", ge=1)],
) -> JSONResponse:
    await BotService.instance().delete_persona(id)
    return SuccessResponse(data=None, msg="人格已删除")


@BotRouter.get("/groups", summary="机器人加入的群列表", response_model=ResponseSchema[list[QqBotGroupOutSchema]])
async def get_groups_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
) -> JSONResponse:
    rows = [QqBotGroupOutSchema.model_validate(item) for item in await BotService.instance().get_group_list()]
    return SuccessResponse(data=rows, msg="查询群列表成功")
