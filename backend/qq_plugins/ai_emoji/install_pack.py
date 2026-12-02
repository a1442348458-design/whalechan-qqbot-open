"""手动安装鲸鱼娘图库；先 import、验证可用，再 clean 移出旧图库。"""

import argparse
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from PIL import Image

PACK = Path(__file__).resolve().parent / "assets" / "whale_chan_v1"


def read_pack(pack: Path = PACK) -> list[dict]:
    rows = json.loads((pack / "manifest.json").read_text(encoding="utf-8"))["emojis"]
    if len(rows) != 16 or len({row["file"] for row in rows}) != 16:
        raise ValueError("需要完整的 16 张表情包")
    for row in rows:
        name = row["file"]
        if Path(name).name != name or not name.startswith("whale_v1_") or not row["meaning"] or not row["tags"]:
            raise ValueError(f"表情配置不完整：{name}")
        content = (pack / name).read_bytes()
        if len(content) > 5 * 1024 * 1024 or hashlib.sha256(content).hexdigest() != row["sha256"]:
            raise ValueError(f"图片校验失败：{name}")
        with Image.open(pack / name) as image:
            image.verify()
        with Image.open(pack / name) as image:
            if image.format != "PNG" or "A" not in image.getbands() or image.getchannel("A").getextrema() != (0, 255):
                raise ValueError(f"图片应为透明 PNG：{name}")
    return rows


def write_config(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def install(plugin: Path, *, clean: bool = False, pack: Path = PACK) -> dict:
    plugin = plugin.resolve()
    images = plugin / "images"
    config_path = plugin / "emojis.json"
    rows = read_pack(pack)
    names = {row["file"] for row in rows}
    config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {"emojis": []}
    old_rows = [row for row in config.get("emojis", []) if row.get("file") not in names]
    new_rows = [{key: value for key, value in row.items() if key != "sha256"} for row in rows]
    images.mkdir(parents=True, exist_ok=True)
    if not clean:
        for row in rows:
            destination = images / row["file"]
            if destination.is_symlink():
                raise ValueError("目标图片不能为符号链接")
            shutil.copyfile(pack / row["file"], destination)
        write_config(config_path, {**config, "emojis": old_rows + new_rows})
        return {"imported": len(rows), "old_entries_retained": len(old_rows)}

    # 清理前必须已经完成导入；缺任何一张图片/含义都保留旧图库。
    configured = {row["file"]: row for row in config.get("emojis", [])}
    for row in rows:
        if configured.get(row["file"]) != next(item for item in new_rows if item["file"] == row["file"]):
            raise ValueError("请先导入并验证新图库，旧图库未清理")
        if hashlib.sha256((images / row["file"]).read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("新图库图片不完整，旧图库未清理")
    old_files = [path for path in images.iterdir() if path.name not in names]
    if any(path.is_symlink() or not path.is_file() or path.resolve().parent != images.resolve() for path in old_files):
        raise ValueError("旧图库包含非普通文件，未清理")
    backup = plugin.parent.parent / "data" / "backups" / "ai_emoji" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup.mkdir(parents=True)
    shutil.copyfile(config_path, backup / "emojis.json")
    (backup / "images").mkdir()
    for path in old_files:
        shutil.move(str(path), str(backup / "images" / path.name))
    write_config(config_path, {**config, "emojis": new_rows})
    return {"active": len(rows), "removed_old_files": len(old_files), "backup": str(backup)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["import", "clean"])
    args = parser.parse_args()
    print(json.dumps(install(Path(__file__).resolve().parent, clean=args.action == "clean"), ensure_ascii=False))
