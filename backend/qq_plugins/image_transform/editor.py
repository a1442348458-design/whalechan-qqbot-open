import asyncio
import json
from base64 import b64decode, b64encode
from dataclasses import dataclass
from io import BytesIO
from typing import Any
from urllib.parse import quote

import httpx
from PIL import Image
from pydantic import SecretStr

from app.modules.qqbot.bot.schema import ImageEditProfileInputSchema, ImageEditProvider
from app.modules.qqbot.core.image_input import MAX_IMAGE_BYTES

_MAX_ENCODED_BYTES = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
_MAX_RESPONSE_BYTES = _MAX_ENCODED_BYTES + 256 * 1024
_DEFAULT_BASE_URL = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "openai": "https://api.openai.com/v1",
    "seedream": "https://ark.cn-beijing.volces.com/api/v3",
}


class ImageEditError(Exception):
    """可直接回复给用户的图生图失败原因。"""


def _cloudflare_reference(image: bytes) -> bytes:
    with Image.open(BytesIO(image), formats=["JPEG"]) as reference:
        reference.thumbnail((511, 511), Image.Resampling.LANCZOS)
        resized = BytesIO()
        reference.save(resized, "JPEG", quality=90)
    return resized.getvalue()


@dataclass(frozen=True)
class ImageEditor:
    provider: ImageEditProvider
    endpoint: str
    model: str
    key: SecretStr

    @classmethod
    def from_profile(cls, profile: ImageEditProfileInputSchema) -> "ImageEditor":
        provider = profile.provider
        model = profile.model
        base = profile.base_url or _DEFAULT_BASE_URL[provider]
        try:
            if provider == "gemini":
                model = model.removeprefix("models/")
                endpoint = f"{base}/models/{quote(model, safe='')}:generateContent"
            elif provider == "openai":
                endpoint = f"{base}/images/edits"
            elif provider == "cloudflare":
                endpoint = f"{base}/ai/run/{model}"
            else:
                endpoint = f"{base}/images/generations"
            httpx.URL(endpoint)
        except (ValueError, httpx.InvalidURL) as exc:
            raise ImageEditError("图生图接口地址或模型配置有误，请联系管理员。") from exc
        return cls(provider, endpoint, model, profile.api_key)

    async def edit(self, client: httpx.AsyncClient, image: bytes | None, prompt: str) -> bytes:
        key = self.key.get_secret_value().strip()
        endpoint = self.endpoint
        if self.provider == "gemini":
            parts = [{"text": prompt}]
            if image is not None:
                parts.insert(0, {"inlineData": {"mimeType": "image/jpeg", "data": b64encode(image).decode("ascii")}})
            options = {
                "headers": {"x-goog-api-key": key},
                "json": {
                    "contents": [{"parts": parts}],
                    "generationConfig": {"responseModalities": ["IMAGE"]},
                },
            }
        elif self.provider == "openai" and image is None:
            endpoint = f"{endpoint.removesuffix('/edits')}/generations"
            options = {
                "headers": {"Authorization": f"Bearer {key}"},
                "json": {"model": self.model, "prompt": prompt, "n": 1},
            }
        elif self.provider == "openai":
            options = {
                "headers": {"Authorization": f"Bearer {key}"},
                "data": {"model": self.model, "prompt": prompt, "n": "1", "output_format": "jpeg"},
                "files": {"image": ("reference.jpg", image, "image/jpeg")},
            }
        elif self.provider == "cloudflare":
            fields = {"prompt": (None, prompt), "width": (None, "896"), "height": (None, "1152")}
            if image is not None:
                reference = await asyncio.to_thread(_cloudflare_reference, image)
                fields["input_image_0"] = ("reference.jpg", reference, "image/jpeg")
            options = {
                "headers": {"Authorization": f"Bearer {key}"},
                "files": fields,
            }
        else:
            payload = {
                "model": self.model,
                "prompt": prompt,
                "size": "1K",
                "response_format": "b64_json",
            }
            if image is not None:
                payload["image"] = f"data:image/jpeg;base64,{b64encode(image).decode('ascii')}"
            options = {"headers": {"Authorization": f"Bearer {key}"}, "json": payload}

        async with client.stream("POST", endpoint, follow_redirects=False, **options) as response:
            if response.status_code in {401, 403}:
                raise ImageEditError("图生图 API 鉴权失败，请联系管理员检查配置。")
            if response.status_code == 429:
                raise ImageEditError("图生图 API 触发限流或额度不足，请稍后再试。")
            if not response.is_success:
                raise ImageEditError(f"图生图接口返回 HTTP {response.status_code}，请稍后再试。")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                    raise ImageEditError("生成结果过大，无法发回 QQ。")
                body.extend(chunk)

        try:
            encoded = self._result_image(json.loads(body))
            if not isinstance(encoded, str) or not encoded:
                raise ValueError
            if len(encoded) > _MAX_ENCODED_BYTES:
                raise ImageEditError("生成图超过 5 MB，无法发回 QQ。")
            output = b64decode(encoded, validate=True)
            if len(output) > MAX_IMAGE_BYTES:
                raise ImageEditError("生成图超过 5 MB，无法发回 QQ。")
            with Image.open(BytesIO(output), formats=["JPEG", "PNG", "WEBP"]) as result:
                if result.width * result.height > 25_000_000:
                    raise ImageEditError("生成图分辨率过高，无法发回 QQ。")
                result.verify()
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ImageEditError("图生图 API 没有返回可发送的图片，请检查模型和接口配置。") from exc
        return output

    def _result_image(self, data: dict[str, Any]) -> str | None:
        if self.provider in {"openai", "seedream"}:
            return data["data"][0]["b64_json"]
        if self.provider == "cloudflare":
            return data["result"]["image"] if data.get("success") else None

        for candidate in data.get("candidates", []):
            for part in candidate.get("content", {}).get("parts", []):
                inline = part.get("inlineData")
                if inline and not part.get("thought") and inline.get("mimeType", "").startswith("image/"):
                    return inline.get("data")
        return None
