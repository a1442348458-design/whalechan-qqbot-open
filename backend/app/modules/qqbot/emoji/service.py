"""AI 表情包管理服务：图片上传 + 含义配置（读写插件目录文件，进程内单例）。

表情包数据存在插件目录 ``qq_plugins/ai_emoji/`` 下：
- ``images/``：表情包图片文件（后台上传）；
- ``emojis.json``：含义/标签配置，形如 ``{"emojis": [{"file": "...", "meaning": "...", "tags": [...]}]}``。

插件 ``ai_emoji`` 每次调用时按文件 mtime 重新读取配置，后台改动后自动生效，无需热重载。
"""

import asyncio
import base64
import hashlib
import json
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any, ClassVar

from fastapi import UploadFile
from PIL import Image

from app.common.enums import RET
from app.core.exceptions import CustomException
from app.core.logger import logger
from app.utils.upload_util import UploadUtil

from ..core.loader import resolve_plugin_dir

# 表情包插件目录名（与 qq_plugins/ai_emoji 保持一致）
EMOJI_PLUGIN_NAME = "ai_emoji"
_CONFIG_FILE = "emojis.json"
_IMAGES_DIR = "images"

# 允许的图片扩展名
_ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}


def image_md5(content: bytes) -> str:
    """稳定的展示编号；不将 MD5 用作安全或鉴权凭证。"""
    return hashlib.md5(content, usedforsecurity=False).hexdigest()


@lru_cache(maxsize=4096)
def _cached_image_hashes(path: Path, signature: tuple[int, ...]) -> tuple[str, str]:
    md5 = hashlib.md5(usedforsecurity=False)
    sha256 = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            md5.update(chunk)
            sha256.update(chunk)
    return md5.hexdigest(), sha256.hexdigest()


def image_file_hashes(path: Path, *, size: int | None = None) -> tuple[str, str] | None:
    """按当前文件状态计算并缓存编号，兼容没有哈希元数据的既有图片。"""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        info = path.stat()
        if size is not None and info.st_size != size:
            return None
        return _cached_image_hashes(path, (info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_ino))
    except OSError:
        return None


class EmojiService:
    """AI 表情包管理服务（进程内单例）。"""

    _instance: ClassVar["EmojiService | None"] = None

    def __init__(self) -> None:
        self._lock = asyncio.Lock()  # 保护 emojis.json 并发读写

    @classmethod
    def instance(cls) -> "EmojiService":
        """获取进程内单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # ================================================= #
    # ******************* 路径 ************************* #
    # ================================================= #

    @staticmethod
    def _plugin_dir() -> Path:
        return resolve_plugin_dir() / EMOJI_PLUGIN_NAME

    @classmethod
    def _images_dir(cls) -> Path:
        return cls._plugin_dir() / _IMAGES_DIR

    @classmethod
    def _config_path(cls) -> Path:
        return cls._plugin_dir() / _CONFIG_FILE

    # ================================================= #
    # ******************* 配置读写 ********************* #
    # ================================================= #

    @classmethod
    def _read_config(cls) -> dict[str, Any]:
        path = cls._config_path()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"emojis": []}
        return data if isinstance(data, dict) else {"emojis": []}

    @classmethod
    def _write_config(cls, data: dict[str, Any]) -> None:
        path = cls._config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)

    # ================================================= #
    # ******************* 对外接口 ********************* #
    # ================================================= #

    async def list_emojis(self, *, keyword: str = "", source: str = "", status: str = "", configured: bool | None = None, page_no: int = 1, page_size: int = 10) -> dict[str, Any]:
        """先按元数据过滤分页，仅为当前页读取图片，避免传输整个图库。"""
        images_dir = self._images_dir()
        config = self._read_config()
        cfg_map: dict[str, dict[str, Any]] = {str(e.get("file")): e for e in config.get("emojis", []) if isinstance(e, dict) and e.get("file")}

        files: list[str] = []
        if images_dir.is_dir():
            files = sorted(p.name for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in _ALLOWED_EXTS)

        keyword = keyword.strip().casefold()
        number = keyword.removeprefix("md5:")
        by_number = len(number) == 32 and all(c in "0123456789abcdef" for c in number)
        result: list[dict[str, Any]] = []
        for name in files:
            cfg = cfg_map.get(name, {})
            meaning = str(cfg.get("meaning") or "")
            tags = [str(t) for t in (cfg.get("tags") or []) if t]
            item_source = str(cfg.get("source") or "upload")
            details = {key: cfg.get(key, "") for key in ("description", "ocr", "tone", "usage", "avoid", "duplicate_of")}
            details.update(status=cfg.get("status", "pending" if item_source == "collected" else "ready"), enabled=cfg.get("enabled", True), confidence=cfg.get("confidence"))
            if source and source != item_source:
                continue
            if status and details["status"] != status:
                continue
            if configured is not None and bool(meaning.strip()) != configured:
                continue
            hashes = await asyncio.to_thread(image_file_hashes, images_dir / name) if by_number else None
            if by_number:
                if not hashes or hashes[0] != number:
                    continue
            elif keyword not in " ".join([name, meaning, *tags, *(str(details[key]) for key in ("description", "ocr", "tone", "usage", "avoid"))]).casefold():
                continue
            result.append(
                {
                    "file": name,
                    "meaning": meaning,
                    "tags": tags,
                    "source": item_source,
                    "source_group_id": cfg.get("source_group_id"),
                    "source_user_id": cfg.get("source_user_id"),
                    **details,
                },
            )
        total = len(result)
        result = result[(page_no - 1) * page_size : page_no * page_size]
        for item in result:
            path = images_dir / item["file"]
            hashes = await asyncio.to_thread(image_file_hashes, path)
            item["image_md5"] = hashes[0] if hashes else ""
            item["data_url"] = self._read_as_data_url(path)
        return {"emojis": result, "total": total}

    async def collect_image(self, content: bytes, meaning: str, tags: list[str], *, group_id: int | None, user_id: int, overwrite: bool = True, metadata: dict | None = None) -> str:
        item, _ = await self.save_collected_image(content, meaning, tags, group_id=group_id, user_id=user_id, overwrite=overwrite, metadata=metadata)
        return item["file"]

    async def save_collected_image(self, content: bytes, meaning: str, tags: list[str], *, group_id: int | None, user_id: int, overwrite: bool = False, metadata: dict | None = None) -> tuple[dict, bool]:
        """持锁复查后保存；返回条目以及是否复用了已有记录。"""
        if not content or len(content) > 5 * 1024 * 1024:
            raise CustomException(msg="图片为空或超过 5MB", code=RET.BAD_REQUEST.code)
        with Image.open(BytesIO(content)) as image:
            if image.width * image.height > 20_000_000:
                raise CustomException(msg="图片分辨率过大", code=RET.BAD_REQUEST.code)
            image.verify()
            ext = {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif", "WEBP": ".webp", "BMP": ".bmp"}.get(image.format)
        if not ext:
            raise CustomException(msg="不支持该图片格式", code=RET.BAD_REQUEST.code)
        filename = "collected_" + hashlib.sha256(content).hexdigest() + ext
        async with self._lock:
            config = self._read_config()
            emojis = config.setdefault("emojis", [])
            duplicate = await asyncio.to_thread(self._find_content, content, emojis)
            if duplicate is not None and (not overwrite or duplicate["file"] != filename):
                return duplicate, True
            existing = next((e for e in emojis if isinstance(e, dict) and e.get("file") == filename), None)
            if existing is None:
                if sum(e.get("source") == "collected" for e in emojis) >= 1000:
                    raise CustomException(msg="已收集 1000 张表情，请在后台清理后继续收集")
                existing = {"file": filename, "source": "collected", "source_group_id": group_id, "source_user_id": user_id}
                emojis.append(existing)
            existing.update(meaning=meaning.strip()[:64], tags=[str(t).strip()[:32] for t in tags[:10] if str(t).strip()])
            existing.update(metadata or {"status": "pending"})
            existing["image_md5"] = image_md5(content)
            images_dir = self._images_dir()
            images_dir.mkdir(parents=True, exist_ok=True)
            (images_dir / filename).write_bytes(content)
            self._write_config(config)
        return dict(existing), False

    async def upload_image(self, file: UploadFile) -> dict[str, Any]:
        """上传表情包图片到 images/ 目录（校验类型与大小，重名覆盖）。"""
        if not file or not file.filename:
            raise CustomException(msg="请选择要上传的文件", code=RET.BAD_REQUEST.code)

        safe_name = UploadUtil.sanitize_filename(file.filename)
        ext = Path(safe_name).suffix.lower()
        if not safe_name or ext not in _ALLOWED_EXTS:
            raise CustomException(msg=f"仅支持图片格式：{', '.join(sorted(_ALLOWED_EXTS))}", code=RET.BAD_REQUEST.code)

        content = await file.read()
        if len(content) > 5 * 1024 * 1024:
            raise CustomException(msg="图片大小不能超过 5MB", code=RET.BAD_REQUEST.code)
        # 内容嗅探：识别到明确的非图片类型则拒绝（webp/bmp 未覆盖时仅靠扩展名）
        detected = UploadUtil.detect_file_type(content[:1024])
        if detected and not detected.startswith("image/"):
            raise CustomException(msg="文件内容不是图片", code=RET.BAD_REQUEST.code)

        async with self._lock:
            images_dir = self._images_dir()
            images_dir.mkdir(parents=True, exist_ok=True)
            config = self._read_config()
            items = config.setdefault("emojis", [])
            duplicate = await asyncio.to_thread(self._find_content, content, items)
            if duplicate is not None:
                return {"file": duplicate["file"], "image_md5": duplicate["image_md5"], "already_exists": True}
            item = next((entry for entry in items if isinstance(entry, dict) and entry.get("file") == safe_name), None)
            if item is None:
                item = {"file": safe_name, "source": "upload"}
                items.append(item)
            item["status"] = "pending"
            item["image_md5"] = image_md5(content)
            (images_dir / safe_name).write_bytes(content)
            self._write_config(config)
        logger.info("表情包图片已上传: {}", safe_name)
        return {"file": safe_name, "image_md5": item["image_md5"], "already_exists": False}

    async def save_config(self, file: str, meaning: str, tags: list[str], details: dict | None = None) -> None:
        """保存/更新一张表情包的含义配置（写 emojis.json）。"""
        file = UploadUtil.sanitize_filename(file)
        if not file or not (self._images_dir() / file).exists():
            raise CustomException(msg=f"图片不存在: {file}（请先上传）", code=RET.NOT_FOUND.code)

        clean_tags = [t.strip() for t in tags if str(t).strip()]
        async with self._lock:
            config = self._read_config()
            emojis = [e for e in config.get("emojis", []) if isinstance(e, dict)]
            for e in emojis:
                if e.get("file") == file:
                    e["meaning"] = meaning.strip()
                    e["tags"] = clean_tags
                    e.update(details or {"status": "ready"})
                    break
            else:
                emojis.append({"file": file, "meaning": meaning.strip(), "tags": clean_tags, **(details or {"status": "ready"})})
            config["emojis"] = emojis
            self._write_config(config)

    def find_content(self, content: bytes) -> dict | None:
        return self._find_content(content, self._read_config().get("emojis", []))

    def _find_content(self, content: bytes, items: list) -> dict | None:
        """从真实文件查重，兼容旧收藏、后台上传及未配置的旧图。"""
        directory = self._images_dir()
        if not directory.is_dir():
            return None
        md5, sha256 = image_md5(content), hashlib.sha256(content).hexdigest()
        by_name = {item["file"]: item for item in items if isinstance(item, dict) and isinstance(item.get("file"), str)}
        prefix = f"collected_{sha256}."
        for path in sorted(directory.iterdir(), key=lambda p: (not p.name.startswith(prefix), p.name)):
            if path.suffix.lower() not in _ALLOWED_EXTS:
                continue
            # MD5 只承担编号；SHA-256 也必须匹配，不因不同图片的 MD5 碰撞而去重。
            if image_file_hashes(path, size=len(content)) == (md5, sha256):
                return {**by_name.get(path.name, {}), "file": path.name, "image_md5": md5}
        return None

    async def analyze_content(self, content: bytes, config: dict, *, ignore_file: str = "") -> dict:
        from .recognition import fingerprint, recognize_emoji

        details = await recognize_emoji(content, config)
        details["fingerprint"] = await asyncio.to_thread(fingerprint, content)
        existing = await asyncio.to_thread(self.find_content, content)
        duplicates = [item for item in self._read_config().get("emojis", []) if item.get("fingerprint")
                      and item.get("file") not in {ignore_file, (existing or {}).get("file")}
                      and (int(item["fingerprint"], 16) ^ int(details["fingerprint"], 16)).bit_count() <= 3]
        if duplicates:
            details.update(status="pending", duplicate_of=duplicates[0]["file"])
        return details

    async def reanalyze(self, file: str, config: dict) -> dict:
        file = UploadUtil.sanitize_filename(file)
        path = self._images_dir() / file
        if not file or not path.is_file():
            raise CustomException(msg="表情图片不存在")
        content = await asyncio.to_thread(path.read_bytes)
        details = await self.analyze_content(content, config, ignore_file=file)
        async with self._lock:
            if not path.is_file():
                raise CustomException(msg="图片已被删除，未保存识别结果")
            data = self._read_config()
            items = data.setdefault("emojis", [])
            item = next((entry for entry in items if entry.get("file") == file), None)
            if item is None:
                item = {"file": file}
                items.append(item)
            details["enabled"] = item.get("enabled", True)
            item.update(details)
            self._write_config(data)
        return details

    async def delete_emoji(self, file: str) -> None:
        """删除表情包图片 + 对应含义配置。"""
        file = UploadUtil.sanitize_filename(file)
        async with self._lock:
            config = self._read_config()
            config["emojis"] = [e for e in config.get("emojis", []) if isinstance(e, dict) and e.get("file") != file]
            self._write_config(config)
        target = self._images_dir() / file
        if target.exists():
            target.unlink(missing_ok=True)
        logger.info("表情包已删除: {}", file)

    # ================================================= #
    # ******************* 内部工具 ********************* #
    # ================================================= #

    @staticmethod
    def _read_as_data_url(path: Path) -> str:
        """列表使用小预览；发送仍读取原文件，动图保留动画。"""
        try:
            with Image.open(path) as image:
                if not getattr(image, "is_animated", False) and max(image.size) > 512:
                    image = image.convert("RGBA")
                    image.thumbnail((512, 512), Image.Resampling.LANCZOS)
                    output = BytesIO()
                    image.save(output, format="WEBP", quality=82)
                    return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode()
            mime = _MIME_BY_EXT.get(path.suffix.lower(), "image/png")
            b64 = base64.b64encode(path.read_bytes()).decode()
            return f"data:{mime};base64,{b64}"
        except (OSError, ValueError):
            return ""
