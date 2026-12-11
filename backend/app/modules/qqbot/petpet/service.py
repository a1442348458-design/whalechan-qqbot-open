"""后台 Petpet 测试复用机器人渲染器，不需要连接 QQ，也不发送消息。"""

import base64
import io
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from app.core.exceptions import CustomException
from app.modules.qqbot.core.loader import resolve_plugin_dir
from qq_plugins.petpet.metadata import save_metadata
from qq_plugins.petpet.plugin import PetpetPlugin

MAX_AVATAR_BYTES = 5 * 1024 * 1024


def renderer() -> PetpetPlugin:
    plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=resolve_plugin_dir() / "petpet"))
    plugin._load_fonts()
    plugin._load_templates()
    return plugin


def data_url(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


async def qq_avatar_preview(qq: int) -> dict[str, str]:
    try:
        image = await renderer()._fetch_avatar(qq)
    except CustomException:
        raise
    except Exception as exc:
        raise CustomException(msg="获取 QQ 头像失败，请检查 QQ 号后重试") from exc

    def encode() -> str:
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        return data_url(buf.getvalue(), "image/png")

    return {"data_url": await run_in_threadpool(encode), "filename": f"qq-{qq}.png"}


def default_avatar_path(role: str) -> Path:
    return resolve_plugin_dir() / "petpet" / "test_avatars" / f"{role}.webp"


def catalog() -> dict:
    plugin = renderer()
    return {
        "templates": plugin.template_catalog(),
        "avatars": {role: data_url(default_avatar_path(role).read_bytes(), "image/webp") for role in ("from", "to")},
    }


def save_meaning(template: str, meaning: str, tags: list[str], usage: str | None = None) -> None:
    plugin = renderer()
    key = plugin._key(template)
    if key is None:
        raise CustomException(msg="找不到该 Petpet 模板，请刷新模板列表")
    try:
        save_metadata(key, meaning, tags, usage)
    except (OSError, ValueError):
        raise CustomException(msg="无法保存 Petpet 含义配置，请检查配置文件和目录权限")


def decode_avatar(content: bytes) -> Image.Image:
    if not content or len(content) > MAX_AVATAR_BYTES:
        raise CustomException(msg="头像不能为空，且每张不能超过 5 MB")
    try:
        with Image.open(io.BytesIO(content)) as source:
            if source.width * source.height > 4096 * 4096:
                raise CustomException(msg="头像尺寸过大，请使用不超过 1600 万像素的图片")
            image = source.convert("RGBA")
            image.thumbnail((640, 640), Image.Resampling.LANCZOS)
            return image
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise CustomException(msg="无法读取头像，请选择有效的 PNG、JPG、WebP 或 GIF 图片")


def render_preview(template: str, from_content: bytes | None, to_content: bytes | None, text: str, from_name: str, to_name: str) -> dict:
    plugin = renderer()
    key = plugin._key(template)
    if key is None:
        raise CustomException(msg="找不到该 Petpet 模板，请刷新模板列表")
    from_img = decode_avatar(from_content if from_content is not None else default_avatar_path("from").read_bytes())
    to_img = decode_avatar(to_content if to_content is not None else default_avatar_path("to").read_bytes())
    try:
        result = plugin._render(key, from_img, to_img, text.split(), {"from": from_name, "to": to_name, "group": "测试群"})
    except CustomException:
        raise
    except Exception:
        from app.core.logger import logger

        logger.exception("petpet 后台测试渲染失败: {}", key)
        raise CustomException(msg=f"模板「{key}」合成失败，请检查素材或更换模板")
    mime = "image/gif" if plugin._templates[key].get("type") == "GIF" else "image/png"
    return {"template": key, "data_url": data_url(result, mime), "filename": f"petpet-{key}.{'gif' if mime == 'image/gif' else 'png'}"}
