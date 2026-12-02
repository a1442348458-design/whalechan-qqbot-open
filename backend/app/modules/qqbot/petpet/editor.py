"""Petpet 制作：无持久草稿，预览与机器人共用原生渲染器。"""

import base64
import binascii
import io
import json
import tempfile
from pathlib import Path, PureWindowsPath
from threading import Lock
from types import SimpleNamespace

from PIL import Image, UnidentifiedImageError

from app.core.exceptions import CustomException
from app.modules.qqbot.core.loader import resolve_plugin_dir
from qq_plugins.petpet.metadata import rename_metadata
from qq_plugins.petpet.plugin import PetpetPlugin

from .schema import PetpetEditorSchema, PetpetRenameSchema
from .service import data_url, decode_avatar, default_avatar_path

MAX_SOURCE_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 24_000_000
_save_lock = Lock()


def rename_template(data: PetpetRenameSchema) -> dict:
    root = resolve_plugin_dir() / "petpet" / "data"
    if data.key == "fonts" or PureWindowsPath(data.key).is_reserved():
        raise CustomException(msg="该模板标识是保留名称，请换一个标识")
    aliases = list(dict.fromkeys(a.strip() for a in data.aliases if a.strip()))
    if any(any(char.isspace() for char in alias) for alias in aliases):
        raise CustomException(msg="中文名称 / 触发别名不能包含空白字符")
    with _save_lock:
        configs = {p.parent.name: p for p in root.glob("*/data.json")}
        source = configs.get(data.template)
        if source is None:
            raise CustomException(msg="找不到该 Petpet 模板，请刷新模板列表")
        destination = root / data.key
        if data.key != data.template and destination.exists():
            raise CustomException(msg="模板标识已存在，请换一个标识")
        names = {data.key, *aliases}
        for key, config in configs.items():
            if key == data.template:
                continue
            existing = json.loads(config.read_text(encoding="utf-8"))
            if names & {key, *existing.get("alias", [])}:
                raise CustomException(msg="模板标识或触发别名与现有模板冲突")
        original = source.read_bytes()
        cfg = json.loads(original)
        cfg["alias"] = aliases
        temporary = source.with_suffix(".tmp")
        temporary.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(source)
        renamed = False
        try:
            if data.key != data.template:
                source.parent.rename(destination)
                renamed = True
                rename_metadata(root.parent, data.template, data.key)
        except Exception:
            if renamed:
                destination.rename(source.parent)
            source.write_bytes(original)
            raise
    return {"template": data.key, "aliases": aliases}


def split_image(content: bytes) -> dict:
    try:
        with Image.open(io.BytesIO(content)) as source:
            count = getattr(source, "n_frames", 1)
            if count > 120 or max(source.size) > 1024 or source.width * source.height * count > MAX_PIXELS:
                raise CustomException(msg="素材最多 120 帧、边长不超过 1024，累计不超过 2400 万像素")
            frames, delays = [], []
            for index in range(count):
                source.seek(index)
                buf = io.BytesIO()
                source.convert("RGBA").save(buf, format="PNG")
                frames.append({"image": data_url(buf.getvalue(), "image/png"), "box": [0, 0, 0, 0]})
                delays.append(max(20, min(2000, int(source.info.get("duration", 65) or 65))))
            return {"frames": frames, "width": source.width, "height": source.height, "delay": round(sum(delays) / count), "delays": delays}
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise CustomException(msg="无法读取素材，请上传 GIF、PNG、JPG 或 WebP 图片") from None


def decode_data(value: str) -> bytes:
    try:
        return base64.b64decode(value.split(",", 1)[-1], validate=True)
    except (ValueError, binascii.Error):
        raise CustomException(msg="图片数据无效，请重新上传") from None


def write_draft(folder: Path, draft: PetpetEditorSchema) -> None:
    if draft.key == "fonts":
        raise CustomException(msg="fonts 是保留目录，请换一个模板标识")
    total, size = 0, None
    if sum(len(frame.image) for frame in draft.frames) > 40_000_000:
        raise CustomException(msg="拆帧数据过大，请缩小素材后重试")
    for index, frame in enumerate(draft.frames):
        try:
            with Image.open(io.BytesIO(decode_data(frame.image))) as source:
                total += source.width * source.height
                if max(source.size) > 1024 or total > MAX_PIXELS or (size and size != source.size):
                    raise CustomException(msg="帧尺寸不一致或素材尺寸过大")
                size = source.size
                boxes = frame.boxes if draft.slots else [frame.box]
                if boxes is None or (draft.slots and len(boxes) != len(draft.slots)):
                    raise CustomException(msg=f"第 {index + 1} 帧的头像位置数量不一致")
                for x, y, w, h in boxes:
                    if min(x, y, w, h) < 0 or x + w > size[0] or y + h > size[1]:
                        raise CustomException(msg=f"第 {index + 1} 帧头像区域超出画布")
                source.convert("RGBA").save(folder / f"{index}.png")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            raise CustomException(msg=f"第 {index + 1} 帧图片无效") from None
    cfg = {
        "type": "GIF" if len(draft.frames) > 1 else "IMG", "delay": draft.delay,
        "alias": list(dict.fromkeys(a.strip() for a in draft.aliases if a.strip())),
        "avatar": [{"type": "TO", "pos": [list(f.box) for f in draft.frames], "round": draft.round,
                    "avatarOnTop": draft.on_top, "fit": draft.fit, "angle": draft.angle, "origin": "CENTER"}],
        "text": [], "inRandomList": draft.in_random,
    }
    if draft.slots:
        cfg["respectAvatarRoles"] = True
        cfg["avatar"] = [
            {"type": slot.role, "pos": [list(frame.boxes[index]) for frame in draft.frames],
             "round": slot.round, "avatarOnTop": slot.on_top, "fit": slot.fit, "angle": slot.angle, "origin": "CENTER"}
            for index, slot in enumerate(draft.slots)
        ]
    (folder / "data.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def preview_draft(draft: PetpetEditorSchema) -> dict:
    avatar = decode_avatar(decode_data(draft.avatar)) if draft.avatar else decode_avatar(default_avatar_path("to").read_bytes())
    from_avatar = decode_avatar(decode_data(draft.from_avatar)) if draft.from_avatar else decode_avatar(default_avatar_path("from").read_bytes())
    with tempfile.TemporaryDirectory(prefix="petpet-preview-") as root:
        folder = Path(root) / draft.key
        folder.mkdir()
        write_draft(folder, draft)
        plugin = PetpetPlugin(None, SimpleNamespace(plugin_dir=Path(root)))
        plugin._data = Path(root)
        plugin._load_templates()
        result = plugin._render(draft.key, from_avatar, avatar, [], {})
    extension = "gif" if len(draft.frames) > 1 else "png"
    return {"data_url": data_url(result, f"image/{extension}"), "filename": f"{draft.key}.{extension}", "template": draft.key}


def save_draft(draft: PetpetEditorSchema) -> dict:
    root = resolve_plugin_dir() / "petpet" / "data"
    root.mkdir(parents=True, exist_ok=True)
    # 完整校验与写入临时目录后再发布，失败不留下半成品，不覆盖现有素材。
    with tempfile.TemporaryDirectory(prefix=".petpet-", dir=root.parent) as temporary:
        folder = Path(temporary) / draft.key
        folder.mkdir()
        write_draft(folder, draft)
        with _save_lock:
            destination = root / draft.key
            if destination.exists():
                raise CustomException(msg="模板标识已存在，请换一个标识，原模板不会被覆盖")
            aliases = {a.strip() for a in draft.aliases if a.strip()} | {draft.key}
            for config in root.glob("*/data.json"):
                try:
                    existing = json.loads(config.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if aliases & ({config.parent.name} | set(existing.get("alias", []))):
                    raise CustomException(msg="模板标识或触发词与现有模板冲突，请修改后保存")
            folder.rename(destination)
    return {"template": draft.key}
