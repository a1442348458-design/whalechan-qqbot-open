"""把插画和来源信息排成每页一张的 PDF。"""

import base64
from io import BytesIO
from textwrap import fill

from PIL import Image, ImageDraw, ImageOps
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import Link

from app.modules.qqbot.core.help_image import _load_font
from app.modules.qqbot.core.pdf import encrypted_pdf, image_pdf


def picture_page(image: bytes, row: dict) -> bytes:
    with Image.open(BytesIO(image)) as source:
        photo = ImageOps.exif_transpose(source).convert("RGBA")
    photo.thumbnail((1800, 2400), Image.Resampling.LANCZOS)
    width = max(1000, photo.width + 48)
    page = Image.new("RGB", (width, photo.height + 166), "white")
    page.paste(photo, ((width - photo.width) // 2, 24), photo.getchannel("A"))
    draw = ImageDraw.Draw(page)
    font = _load_font(22)
    title = fill(" ".join(row["title"].split()), width=42, max_lines=2, placeholder="…")
    author = fill(f"作者：{row['author']}", width=42, max_lines=1, placeholder="…")
    draw.multiline_text((24, photo.height + 43), title, font=font, fill="#17283A")
    draw.text((24, photo.height + 103), author, font=font, fill="#46576B")
    draw.text((24, photo.height + 132), row["source"], font=font, fill="#175B9A")
    return image_pdf(page)


def pdf_attachment(pages: list[tuple[dict, bytes]]) -> str:
    with PdfWriter() as writer:
        for index, (row, data) in enumerate(pages):
            page = writer.add_page(PdfReader(BytesIO(data)).pages[0])
            writer.add_annotation(index, Link(rect=(0, 0, float(page.mediabox.width), 22), url=row["source"]))
        return "base64://" + base64.b64encode(encrypted_pdf(writer)).decode("ascii")
