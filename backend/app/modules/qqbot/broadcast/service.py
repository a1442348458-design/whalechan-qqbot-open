"""群发图文内容校验与 OneBot 消息段构建，不保存临时图片文件。"""

import base64
from io import BytesIO

from PIL import Image

from app.core.exceptions import CustomException

MAX_IMAGES = 9
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 10 * 1024 * 1024


def prepare_message(text: str, images: list[bytes]) -> list[dict]:
    if not text and not images:
        raise CustomException(msg="请填写消息或选择图片")
    if len(text) > 4000 or len(images) > MAX_IMAGES:
        raise CustomException(msg="文字不能超过4000字，图片不能超过9张")
    if sum(len(content) for content in images) > MAX_TOTAL_BYTES:
        raise CustomException(msg="图片总大小不能超过10MB")
    segments = [{"type": "text", "data": {"text": text}}] if text else []
    for content in images:
        if not content or len(content) > MAX_IMAGE_BYTES:
            raise CustomException(msg="单张图片须为1字节至5MB")
        try:
            with Image.open(BytesIO(content)) as image:
                if image.format not in {"PNG", "JPEG", "GIF", "WEBP", "BMP"} or image.width * image.height > 20_000_000:
                    raise CustomException(msg="仅支持PNG、JPG、GIF、WEBP、BMP图片，单张不超过2000万像素")
                image.verify()
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            raise CustomException(msg="图片内容损坏或格式不支持，请重新选择")
        segments.append({"type": "image", "data": {"file": "base64://" + base64.b64encode(content).decode("ascii")}})
    return segments
