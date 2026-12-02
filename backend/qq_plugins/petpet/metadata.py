"""模板语义：内置含义 + 后台覆盖值，机器人每次查询时读取，保存后即时生效。"""

import json
from pathlib import Path
from threading import Lock

from app.config.path_conf import BASE_DIR
from app.core.logger import logger

OVERRIDES_PATH = BASE_DIR / "data" / "petpet" / "meanings.json"
_write_lock = Lock()


def _read(path: Path, *, strict: bool = False) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or any(not isinstance(value, dict) for value in data.values()):
            raise ValueError("模板含义配置必须为对象")
        return data
    except (OSError, ValueError):
        if strict:
            raise
        logger.warning("无法读取 Petpet 含义配置，使用内置说明: {}", path)
        return {}


def load_metadata(plugin_dir: Path) -> dict:
    result = _read(plugin_dir / "meanings.json")
    for key, value in _read(OVERRIDES_PATH).items():
        result[key] = {**result.get(key, {}), **value}
    return result


def save_metadata(key: str, meaning: str, tags: list[str], usage: str | None = None) -> None:
    with _write_lock:
        data = _read(OVERRIDES_PATH, strict=True)
        data[key] = {**data.get(key, {}), "meaning": meaning.strip(), "tags": list(dict.fromkeys(tag.strip() for tag in tags if tag.strip()))}
        if usage is not None:
            data[key]["usage"] = usage.strip()
        _write(data)


def rename_metadata(plugin_dir: Path, old_key: str, new_key: str) -> None:
    with _write_lock:
        data = _read(OVERRIDES_PATH, strict=True)
        value = load_metadata(plugin_dir).get(old_key, {})
        data.pop(old_key, None)
        data[new_key] = value
        _write(data)


def _write(data: dict) -> None:
    OVERRIDES_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = OVERRIDES_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(OVERRIDES_PATH)
