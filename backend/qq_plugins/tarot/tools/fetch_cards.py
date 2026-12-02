"""塔罗牌面图下载工具（tarot 插件自带，非插件运行时加载）。

素材来源
--------
Rider-Waite-Smith（韦特塔罗）全套 78 张牌面图，**公有领域**（1909 年出版）：
- 图源仓库：https://github.com/mixvlad/TarotCards （MIT；rider-waite 牌组注释为 Public Domain）
- 直链：https://raw.githubusercontent.com/mixvlad/TarotCards/master/tarot/rider-waite/720px/{文件名}
- 备用 CDN：https://cdn.jsdelivr.net/gh/mixvlad/TarotCards@master/tarot/rider-waite/720px/{文件名}

处理逻辑：下载 → 校验（RIFF/图片 magic）→ 等比缩放到最大宽度 600px → JPEG 质量 85 重编码，
控制单张体积（约 100-150KB），避免 QQ 发送过大。

用法
----
    python qq_plugins/tarot/tools/fetch_cards.py
"""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

import httpx
from PIL import Image

PLUGIN_DIR = Path(__file__).resolve().parent.parent
CARDS_DIR = PLUGIN_DIR / "cards"

_RAW = "https://raw.githubusercontent.com/mixvlad/TarotCards/master/tarot/rider-waite/720px/{name}"
_JSD = "https://cdn.jsdelivr.net/gh/mixvlad/TarotCards@master/tarot/rider-waite/720px/{name}"
SOURCES = (_RAW, _JSD)

# 大阿卡纳 22 张（文件名与仓库一致）
_MAJOR = [
    "00_Fool", "01_Magician", "02_High_Priestess", "03_Empress", "04_Emperor", "05_Hierophant",
    "06_Lovers", "07_Chariot", "08_Strength", "09_Hermit", "10_Wheel_of_Fortune", "11_Justice",
    "12_Hanged_Man", "13_Death", "14_Temperance", "15_Devil", "16_Tower", "17_Star",
    "18_Moon", "19_Sun", "20_Judgement", "21_World",
]
# 小阿卡纳 56 张（四花色 × 1-14）
_SUITS = ("Cups", "Pents", "Swords", "Wands")

MAX_WIDTH = 600  # 等比缩放的最大宽度
JPEG_QUALITY = 85


def _all_files() -> list[str]:
    files = [f"{name}.jpg" for name in _MAJOR]
    files += [f"{suit}{i:02d}.jpg" for suit in _SUITS for i in range(1, 15)]
    return files


def _shrink(content: bytes) -> bytes:
    """等比缩放到 MAX_WIDTH 内并重编码为 JPEG（控制体积）。"""
    img = Image.open(io.BytesIO(content)).convert("RGB")
    if img.width > MAX_WIDTH:
        height = round(img.height * MAX_WIDTH / img.width)
        img = img.resize((MAX_WIDTH, height), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    return buf.getvalue()


async def _fetch(client: httpx.AsyncClient, name: str) -> bytes | None:
    for source in SOURCES:
        for _attempt in range(2):
            try:
                resp = await client.get(source.format(name=name))
                if resp.status_code == 200 and resp.content.startswith(b"\xff\xd8"):
                    return resp.content
            except Exception:  # noqa: BLE001
                continue
    return None


async def main() -> int:
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    files = _all_files()
    ok, fail = 0, 0
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        for name in files:
            raw = await _fetch(client, name)
            if raw is None:
                print(f"[失败] {name}")
                fail += 1
                continue
            data = _shrink(raw)
            (CARDS_DIR / name).write_bytes(data)
            ok += 1
            print(f"[完成] {name:<26} {len(raw) // 1024:>4}KB -> {len(data) // 1024:>4}KB")
    total_mb = sum(f.stat().st_size for f in CARDS_DIR.glob("*.jpg")) / 1024 / 1024
    print(f"\n完成: 成功 {ok} / 失败 {fail}，共 {total_mb:.1f} MB")
    return fail


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
