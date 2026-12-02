import random
from base64 import b64encode
from collections.abc import Iterator
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from string import hexdigits
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from app.common.enums import RET
from app.config.path_conf import BASE_DIR
from app.core.base_schema import PageResultSchema
from app.core.exceptions import CustomException

from .schema import MemeImageSchema, MemeListItemSchema

ARCHIVE_DIR = BASE_DIR / "data" / "meme_archive"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 25_000_000
_IMAGE_FORMATS = {
    "JPEG": ("image/jpeg", (".jpg", ".jpeg")),
    "PNG": ("image/png", (".png",)),
    "GIF": ("image/gif", (".gif",)),
    "WEBP": ("image/webp", (".webp",)),
    "BMP": ("image/bmp", (".bmp",)),
}


def _make_thumbnail(content: bytes) -> tuple[str, bytes]:
    try:
        with Image.open(BytesIO(content), formats=list(_IMAGE_FORMATS)) as image:
            image_format = image.format
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise CustomException(msg="图片分辨率不能超过 2500 万像素")
            image.verify()

        with Image.open(BytesIO(content), formats=[image_format]) as image:
            # 动图只取首帧生成缩略图，保存和下载仍使用原始文件。
            thumbnail = ImageOps.exif_transpose(image).convert("RGBA")
            thumbnail.thumbnail((128, 128))
            output = BytesIO()
            thumbnail.save(output, format="WEBP", quality=75)
            return image_format, output.getvalue()
    except Image.DecompressionBombError as exc:
        raise CustomException(msg="图片分辨率不能超过 2500 万像素") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise CustomException(msg="无法读取图片，请上传有效的 JPG、PNG、GIF、WebP 或 BMP 文件") from exc


def save_image(filename: str, content: bytes) -> MemeImageSchema:
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise CustomException(msg="图片不能为空，且单张不能超过 10 MB")

    image_format, thumbnail = _make_thumbnail(content)
    media_type, extensions = _IMAGE_FORMATS[image_format]
    filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    filename = "".join(char for char in filename if char.isprintable()).strip()
    suffix = Path(filename).suffix
    stem = filename.removesuffix(suffix).strip(" .")[:200] or "图片"
    filename = stem + (suffix if suffix.lower() in extensions else extensions[0])

    image = MemeImageSchema(id=uuid4(), filename=filename, size=len(content), media_type=media_type, created_time=datetime.now(UTC))
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".upload-", dir=ARCHIVE_DIR) as temporary:
        staging = Path(temporary)
        (staging / "original").write_bytes(content)
        (staging / "thumbnail.webp").write_bytes(thumbnail)
        (staging / "metadata.json").write_text(image.model_dump_json(), encoding="utf-8")
        staging.rename(ARCHIVE_DIR / image.id.hex)
    return image


def _image_folders() -> Iterator[Path]:
    for folder in ARCHIVE_DIR.iterdir() if ARCHIVE_DIR.is_dir() else ():
        if len(folder.name) == 32 and all(char in hexdigits for char in folder.name):
            yield folder


def read_random_image() -> bytes | None:
    folders = list(_image_folders())
    random.shuffle(folders)
    for folder in folders:
        try:
            return (folder / "original").read_bytes()
        except FileNotFoundError:
            # 图片可能刚被后台删除，尝试下一条候选记录。
            continue
    return None


def list_images(keyword: str, page_no: int, page_size: int) -> PageResultSchema[MemeListItemSchema]:
    keyword = keyword.strip().casefold()
    images = []
    for folder in _image_folders():
        try:
            image = MemeImageSchema.model_validate_json((folder / "metadata.json").read_bytes())
        except FileNotFoundError:
            continue
        if keyword in image.filename.casefold():
            images.append(image)

    images.sort(key=lambda image: (image.created_time, image.id), reverse=True)
    offset = (page_no - 1) * page_size
    items = []
    for image in images[offset : offset + page_size]:
        item = MemeListItemSchema(**image.model_dump())
        try:
            thumbnail = (ARCHIVE_DIR / image.id.hex / "thumbnail.webp").read_bytes()
        except FileNotFoundError:
            pass
        else:
            item.thumbnail = f"data:image/webp;base64,{b64encode(thumbnail).decode('ascii')}"
        items.append(item)

    return PageResultSchema(items=items, total=len(images), page_no=page_no, page_size=page_size, has_next=offset + page_size < len(images))


def read_image(image_id: UUID) -> tuple[MemeImageSchema, bytes]:
    folder = ARCHIVE_DIR / image_id.hex
    try:
        metadata = MemeImageSchema.model_validate_json((folder / "metadata.json").read_bytes())
        return metadata, (folder / "original").read_bytes()
    except FileNotFoundError as exc:
        raise CustomException(code=RET.NOT_FOUND.code, msg="吊图不存在") from exc


def delete_image(image_id: UUID) -> None:
    folder = ARCHIVE_DIR / image_id.hex
    try:
        with TemporaryDirectory(prefix=".delete-", dir=ARCHIVE_DIR) as temporary:
            folder.rename(Path(temporary) / "image")
    except FileNotFoundError as exc:
        raise CustomException(code=RET.NOT_FOUND.code, msg="吊图不存在") from exc
