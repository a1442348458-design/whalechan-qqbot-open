from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Security, UploadFile
from starlette.concurrency import run_in_threadpool

from app.common.response import SuccessResponse
from app.core.base_schema import AuthSchema
from app.core.dependencies import AuthPermission
from app.core.exceptions import CustomException
from app.core.router_class import OperationLogRoute

from .editor import MAX_SOURCE_BYTES, preview_draft, rename_template, save_draft, split_image
from .schema import PetpetEditorSchema, PetpetMeaningSchema, PetpetRenameSchema
from .service import MAX_AVATAR_BYTES, catalog, qq_avatar_preview, render_preview, save_meaning

PetpetRouter = APIRouter(route_class=OperationLogRoute, prefix="/petpet", tags=["QQ机器人-Petpet"])
QueryAuth = Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:query"]))]
UpdateAuth = Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:bot:update"]))]


@PetpetRouter.post("/rename", summary="修改 Petpet 模板标识与中文名称")
async def rename(auth: UpdateAuth, data: PetpetRenameSchema):
    from app.modules.qqbot.core.service import QqBotService

    result = await run_in_threadpool(rename_template, data)
    core = QqBotService.instance()
    msg = "模板名称已保存"
    if core.plugins.get("petpet") is not None:
        if not await core.plugins.reload_plugin("petpet"):
            msg += "；插件重载失败，请在插件管理中重新加载 Petpet"
    return SuccessResponse(data=result, msg=msg)


@PetpetRouter.post("/editor/split", summary="上传动图或静态图片并拆帧")
async def editor_split(auth: UpdateAuth, file: Annotated[UploadFile, File()]):
    content = await file.read(MAX_SOURCE_BYTES + 1)
    if len(content) > MAX_SOURCE_BYTES:
        raise CustomException(msg="素材不能超过 15 MB")
    return SuccessResponse(data=await run_in_threadpool(split_image, content))


@PetpetRouter.post("/editor/preview", summary="预览未保存的 Petpet 模板")
async def editor_preview(auth: UpdateAuth, data: PetpetEditorSchema):
    return SuccessResponse(data=await run_in_threadpool(preview_draft, data))


@PetpetRouter.post("/editor/save", summary="保存新 Petpet 原生模板")
async def editor_save(auth: UpdateAuth, data: PetpetEditorSchema):
    result = await run_in_threadpool(save_draft, data)
    return SuccessResponse(data=result, msg="模板已保存；请在插件管理中重载 Petpet 后用于机器人")


@PetpetRouter.get("/templates", summary="Petpet 模板及两张本地测试头像")
async def templates(auth: QueryAuth):
    return SuccessResponse(data=await run_in_threadpool(catalog))


@PetpetRouter.get("/avatar", summary="获取 QQ 头像用于 Petpet 合成测试")
async def avatar(auth: QueryAuth, qq: Annotated[int, Query(ge=10000, le=999999999999)]):
    return SuccessResponse(data=await qq_avatar_preview(qq))


@PetpetRouter.post("/meaning", summary="保存 Petpet 含义与标签（AI 查询即时生效）")
async def meaning(auth: UpdateAuth, data: PetpetMeaningSchema):
    if not data.meaning.strip():
        raise CustomException(msg="表情含义不能为空")
    await run_in_threadpool(save_meaning, data.template, data.meaning, data.tags, data.usage.strip() or None)
    return SuccessResponse(msg="Petpet 含义已保存，AI 查询立即生效")


@PetpetRouter.post("/render", summary="使用本地头像测试合成 Petpet（不发送 QQ 消息）")
async def render(
    auth: QueryAuth,
    template: Annotated[str, Form(min_length=1, max_length=80)],
    from_avatar: Annotated[UploadFile | None, File()] = None,
    to_avatar: Annotated[UploadFile | None, File()] = None,
    text: Annotated[str, Form(max_length=500)] = "",
    from_name: Annotated[str, Form(max_length=64)] = "发起者",
    to_name: Annotated[str, Form(max_length=64)] = "被@的人",
):
    contents = []
    for upload in (from_avatar, to_avatar):
        content = await upload.read(MAX_AVATAR_BYTES + 1) if upload is not None else None
        if content is not None and len(content) > MAX_AVATAR_BYTES:
            raise CustomException(msg="每张头像不能超过 5 MB")
        contents.append(content)
    result = await run_in_threadpool(render_preview, template, *contents, text, from_name, to_name)
    return SuccessResponse(data=result, msg="合成成功")
