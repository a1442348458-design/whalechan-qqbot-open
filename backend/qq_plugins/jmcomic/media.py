"""JM 数据获取和媒体转换。所有网络与图像操作由插件放到工作线程执行。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from itertools import islice
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from jmcomic import JmMagicConstants, JmOption
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter

from app.modules.qqbot.core.help_image import _load_font
from app.modules.qqbot.core.pdf import encrypted_pdf, image_pdf


class ChapterOutOfRange(ValueError):
    def __init__(self, chapter_count: int) -> None:
        super().__init__(chapter_count)
        self.chapter_count = chapter_count


def new_client(*, impl: str | None = None):
    option = JmOption.default()
    option.client.retry_times = 1
    return option.new_jm_client(impl=impl, timeout=25)


def ranking(period: str, limit: int) -> list[tuple[str, str]]:
    periods = {
        "today": JmMagicConstants.TIME_TODAY,
        "week": JmMagicConstants.TIME_WEEK,
        "month": JmMagicConstants.TIME_MONTH,
    }
    pages = new_client().categories_filter_gen(
        page=1, time=periods[period], category=JmMagicConstants.CATEGORY_ALL,
        order_by=JmMagicConstants.ORDER_BY_VIEW,
    )
    if period != "month":
        return list(islice(next(pages, ()), limit))
    return list(islice((item for page in pages for item in page), limit))


def _cover(entry: tuple[str, str]) -> tuple[str, str, bytes | None]:
    album_id, title = entry
    try:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cover.png"
            new_client().download_album_cover(album_id, str(path))
            with Image.open(path) as cover, BytesIO() as buffer:
                cover.thumbnail((144, 224), Image.Resampling.LANCZOS)
                cover.convert("RGB").save(buffer, format="JPEG", quality=85)
                return album_id, title, buffer.getvalue()
    except Exception:
        return album_id, title, None


def illustrated_results(period: str, keyword: str = "", limit: int = 10):
    if keyword:
        matches = list(islice(new_client().search_site(search_query=keyword, page=1), limit))
    else:
        matches = ranking(period, limit)
    with ThreadPoolExecutor(max_workers=5) as executor:
        return list(executor.map(_cover, matches))


def results_pdf(title: str, matches: list[tuple[str, str, bytes | None]]) -> bytes:
    heading = _load_font(38, bold=True)
    body = _load_font(27)
    per_page = 4
    with PdfWriter() as writer:
        for start in range(0, len(matches), per_page):
            page = Image.new("RGB", (1000, 1414), "white")
            draw = ImageDraw.Draw(page)
            draw.multiline_text(
                (64, 44), _wrap_title(title, heading, 872, max_lines=2),
                font=heading, fill="#153658", spacing=6,
            )
            draw.text((64, 153), "发送「验车 作品ID」试读，或发送「jm下载 作品ID」下载。", font=body, fill="#46576B")
            for index, (album_id, name, cover) in enumerate(matches[start:start + per_page], start=start + 1):
                y = 214 + (index - start - 1) * 278
                draw.line((64, y, 936, y), fill="#D5DFEA", width=2)
                text_x = 64
                if cover is not None:
                    with Image.open(BytesIO(cover)) as image:
                        page.paste(image, (64, y + 22))
                    text_x = 236
                draw.text((text_x, y + 26), f"{index:02d}    JM{album_id}", font=body, fill="#175B9A")
                draw.multiline_text(
                    (text_x, y + 76), _wrap_title(name, body, 936 - text_x, max_lines=4),
                    font=body, fill="#17283A", spacing=9,
                )
            draw.text(
                (936, 1350), f"{start // per_page + 1} / {ceil(len(matches) / per_page)}",
                font=body, fill="#46576B", anchor="ra",
            )
            writer.add_page(PdfReader(BytesIO(image_pdf(page))).pages[0])
        return encrypted_pdf(writer)


def _wrap_title(title: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, width: int, *, max_lines: int) -> str:
    lines = [""]
    for char in " ".join(str(title).split()):
        if font.getlength(lines[-1] + char + "…") > width:
            if len(lines) == max_lines:
                lines[-1] += "…"
                break
            lines.append("")
        lines[-1] += char
    return "\n".join(lines)


def _page_paths(client, chapter, directory: Path, *, limit: int | None = None, workers: int = 1) -> Iterator[Path]:
    photo = client.get_photo_detail(chapter.photo_id, fetch_album=False)
    if not len(photo):
        client = new_client(impl="html")
        photo = client.get_photo_detail(chapter.photo_id, fetch_album=False)
    pages = enumerate(islice(photo, limit), start=1)

    def fetch(page):
        index, image = page
        path = directory / f"{index:04d}.jpg"
        client.download_by_image_detail(image, str(path))
        return path

    if workers == 1:
        yield from map(fetch, pages)
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            yield from executor.map(fetch, pages)


def preview_pdf(album_id: str, page_limit: int = 6) -> tuple[bytes, int]:
    client = new_client()
    album = client.get_album_detail(album_id)
    chapter = next(iter(album), None)
    if chapter is None:
        return b"", 0
    return _chapter_pdf(client, chapter, limit=page_limit)


def download_pdf(album_id: str, chapter_number: int = 1) -> tuple[bytes, int]:
    client = new_client()
    album = client.get_album_detail(album_id)
    chapter_count = len(album)
    if not 1 <= chapter_number <= chapter_count:
        raise ChapterOutOfRange(chapter_count)
    pdf, page_count = _chapter_pdf(client, album[chapter_number - 1], workers=4)
    if not page_count:
        raise ValueError("作品没有可下载的页面")
    return pdf, chapter_count


def _chapter_pdf(client, chapter, *, limit: int | None = None, workers: int = 1) -> tuple[bytes, int]:
    with TemporaryDirectory() as directory, PdfWriter() as writer:
        for path in _page_paths(client, chapter, Path(directory), limit=limit, workers=workers):
            with Image.open(path) as page:
                writer.add_page(PdfReader(BytesIO(image_pdf(page))).pages[0])
            path.unlink()
        page_count = len(writer.pages)
        if not page_count:
            return b"", 0
        return encrypted_pdf(writer), page_count
