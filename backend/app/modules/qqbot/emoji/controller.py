"""AI 表情包管理页 HTTP 接口（挂载于 ``/api/v1/qqbot/emoji``）。

接口总览：
- ``GET    /list``     表情包列表（含 base64 预览）
- ``POST   /upload``   上传表情包图片（multipart，保存到插件 images/ 目录）
- ``POST   /save``     保存/更新表情含义配置
- ``DELETE /delete``   删除表情包（图片 + 配置）
"""

from typing import Annotated

from fastapi import APIRouter, Body, File, Query, Security, UploadFile
from fastapi.responses import JSONResponse

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema
from app.core.dependencies import AuthPermission
from app.core.router_class import OperationLogRoute

from .schema import EmojiDeleteSchema, EmojiListOutSchema, EmojiSaveSchema, EmojiUploadOutSchema
from .service import EmojiService

EmojiRouter = APIRouter(route_class=OperationLogRoute, prefix="/emoji", tags=["QQ机器人-表情包"])

_PERM_QUERY = "module_qqbot:bot:query"
_PERM_UPDATE = "module_qqbot:bot:update"


@EmojiRouter.get("/list", summary="表情包列表", response_model=ResponseSchema[EmojiListOutSchema])
async def list_emoji_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_QUERY]))],
    keyword: Annotated[str, Query(max_length=255)] = "",
    source: Annotated[str, Query(pattern="^(upload|collected)?$")] = "",
    status: Annotated[str, Query(pattern="^(ready|pending|rejected)?$")] = "",
    configured: bool | None = None,
    page_no: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
) -> JSONResponse:
    result = await EmojiService.instance().list_emojis(keyword=keyword, source=source, status=status, configured=configured, page_no=page_no, page_size=page_size)
    return SuccessResponse(data=result, msg="查询表情包成功")


@EmojiRouter.post("/upload", summary="上传表情包图片", response_model=ResponseSchema[EmojiUploadOutSchema])
async def upload_emoji_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    file: Annotated[UploadFile, File(description="表情包图片")],
) -> JSONResponse:
    result = await EmojiService.instance().upload_image(file)
    if result["already_exists"]:
        return SuccessResponse(data=result, msg="图库已有完全相同的图片，未重复上传")

    from app.core.logger import logger
    from app.modules.qqbot.core.service import QqBotService

    try:
        await EmojiService.instance().reanalyze(result["file"], await QqBotService.instance().get_ai_runtime_config())
    except Exception as exc:
        logger.warning("上传表情自动识别失败: {}", type(exc).__name__)
        return SuccessResponse(data=result, msg="图片已上传，自动识别失败，请在表情包列表中重试或手动配置")
    return SuccessResponse(data=result, msg="表情包已上传并完成识别")


@EmojiRouter.post("/save", summary="保存表情含义配置", response_model=ResponseSchema[None])
async def save_emoji_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[EmojiSaveSchema, Body(description="表情配置")],
) -> JSONResponse:
    await EmojiService.instance().save_config(data.file, data.meaning, data.tags, data.model_dump(exclude={"file", "meaning", "tags"}))
    return SuccessResponse(data=None, msg="表情含义已保存")


@EmojiRouter.post("/analyze", summary="识别或重新识别已有表情的含义和场景")
async def analyze_emoji_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: EmojiDeleteSchema,
) -> JSONResponse:
    from app.core.exceptions import CustomException
    from app.modules.qqbot.core.service import QqBotService

    try:
        result = await EmojiService.instance().reanalyze(data.file, await QqBotService.instance().get_ai_runtime_config())
    except CustomException:
        raise
    except Exception as exc:
        from app.core.logger import logger

        logger.warning("后台表情识别失败: {}", type(exc).__name__)
        raise CustomException(msg="识别失败，请检查图片和支持视觉的 AI 配置后重试") from None
    return SuccessResponse(data=result, msg="识别完成，低置信度或相似图片需人工确认")


@EmojiRouter.delete("/delete", summary="删除表情包", response_model=ResponseSchema[None])
async def delete_emoji_controller(
    auth: Annotated[AuthSchema, Security(AuthPermission([_PERM_UPDATE]))],
    data: Annotated[EmojiDeleteSchema, Body(description="表情文件名")],
) -> JSONResponse:
    await EmojiService.instance().delete_emoji(data.file)
    return SuccessResponse(data=None, msg="表情包已删除")
