"""把 OneBot 图片段转为模型可直接读取的图片，避免模型端拉取 QQ 临时链接失败。"""

import asyncio
import base64
from io import BytesIO
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps

from app.core.logger import logger
from app.modules.message.websocket.message import MessageSegment

MAX_IMAGES = 4
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def qq_image_url(data: dict) -> str:
    """仅接受 QQ 图片 CDN；不读取消息中的本地路径，也不跟随重定向。"""
    url = str(data.get("url") or data.get("file") or "")
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or port not in {None, 80, 443}:
        return ""
    if host != "q1.qlogo.cn" and not any(host == domain or host.endswith("." + domain) for domain in ("qpic.cn", "qq.com", "multimedia.nt.qq.com.cn", "gtimg.cn")):
        return ""
    return url


def normalize_qq_image(content: bytes) -> bytes:
    """校验模型输入尺寸并统一为 JPEG，去除原图元数据。"""
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise ValueError("图片为空或超过 5MB")
    with Image.open(BytesIO(content)) as image:
        if image.width * image.height > 20_000_000:
            raise ValueError("图片分辨率过大")
        # 动图取首帧；统一 JPEG 以兼容不同模型的图片格式限制。
        image = ImageOps.exif_transpose(image).convert("RGB")
        image.thumbnail((2048, 2048))
        output = BytesIO()
        image.save(output, format="JPEG", quality=90)
    return output.getvalue()


async def read_qq_image(client: httpx.AsyncClient, segment: MessageSegment) -> bytes:
    """读取单个 QQ 图片段，仅允许 Base64 或 QQ CDN，限制下载大小。"""
    file = str(segment.data.get("file") or "")
    if file.startswith("base64://"):
        encoded = file.removeprefix("base64://")
        if len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
            raise ValueError("图片超过 5MB")
        content = base64.b64decode(encoded, validate=True)
        if len(content) > MAX_IMAGE_BYTES:
            raise ValueError("图片超过 5MB")
        return content

    url = qq_image_url(segment.data)
    if not url:
        raise ValueError("无可用的 QQ 图片链接")
    content = bytearray()
    async with client.stream("GET", url, follow_redirects=False) as response:
        if response.is_redirect:
            raise ValueError("不接受图片重定向")
        response.raise_for_status()
        async for chunk in response.aiter_bytes():
            if len(content) + len(chunk) > MAX_IMAGE_BYTES:
                raise ValueError("图片超过 5MB")
            content.extend(chunk)
    return bytes(content)


async def prepare_image_content(segments: list[MessageSegment]) -> list[dict]:
    """有界读取当前消息的图片；失败时明确告知模型不可见，保留同条消息中的其他图片。"""
    images = [seg for seg in segments if seg.type == "image"]
    if not images:
        return []
    blocks = []
    async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=False) as client:
        for index, seg in enumerate(images[:MAX_IMAGES], start=1):
            try:
                content = await read_qq_image(client, seg)
                jpeg = await asyncio.to_thread(normalize_qq_image, content)
                data_url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
                blocks.append({"type": "image_url", "image_url": {"url": data_url}})
            except Exception as exc:
                logger.warning("AI 图片读取失败: index={} error={}", index, type(exc).__name__)
                blocks.append({"type": "text", "text": f"【第 {index} 张图片读取失败，无法看到内容，请告知用户重新发送；不要猜测图片内容。】"})
    if len(images) > MAX_IMAGES:
        blocks.append({"type": "text", "text": f"【本条消息只读取前 {MAX_IMAGES} 张图片，其余图片未读取。】"})
    return blocks
