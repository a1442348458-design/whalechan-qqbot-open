from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, Response, Security, UploadFile

from app.common.response import ResponseSchema, SuccessResponse
from app.core.base_schema import AuthSchema, PageResultSchema
from app.core.dependencies import AuthPermission
from app.core.router_class import OperationLogRoute

from . import service
from .schema import MemeImageSchema, MemeListItemSchema

MemeArchiveRouter = APIRouter(route_class=OperationLogRoute, prefix="/meme-archive", tags=["QQ机器人-吊图"])
QueryAuth = Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:meme_archive:query"]))]
UpdateAuth = Annotated[AuthSchema, Security(AuthPermission(["module_qqbot:meme_archive:update"]))]


@MemeArchiveRouter.get("/list", summary="吊图列表", response_model=ResponseSchema[PageResultSchema[MemeListItemSchema]])
def list_memes(
    auth: QueryAuth,
    keyword: Annotated[str, Query(max_length=255)] = "",
    page_no: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 10,
) -> SuccessResponse:
    return SuccessResponse(data=service.list_images(keyword, page_no, page_size))


@MemeArchiveRouter.post("/upload", summary="上传吊图", response_model=ResponseSchema[MemeImageSchema])
def upload_meme(auth: UpdateAuth, file: Annotated[UploadFile, File(description="吊图原图")]) -> SuccessResponse:
    content = file.file.read(service.MAX_IMAGE_BYTES + 1)
    return SuccessResponse(data=service.save_image(file.filename or "", content), msg="吊图已保存")


@MemeArchiveRouter.get("/{image_id}/original", summary="读取吊图原图", response_class=Response)
def get_meme_image(auth: QueryAuth, image_id: UUID) -> Response:
    image, content = service.read_image(image_id)
    return Response(content=content, media_type=image.media_type, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@MemeArchiveRouter.delete("/{image_id}", summary="删除吊图", response_model=ResponseSchema[None])
def delete_meme(auth: UpdateAuth, image_id: UUID) -> SuccessResponse:
    service.delete_image(image_id)
    return SuccessResponse(msg="吊图已删除")
