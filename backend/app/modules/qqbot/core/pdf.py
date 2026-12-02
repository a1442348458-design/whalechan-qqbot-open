"""PDF 附件的图像编码与加密。"""

from datetime import datetime
from io import BytesIO
from zoneinfo import ZoneInfo

from PIL import Image
from pypdf import PdfWriter

PDF_PASSWORD = "1"
_TIMEZONE = ZoneInfo("Asia/Shanghai")


def pdf_filename() -> str:
    timestamp = datetime.now(_TIMEZONE).strftime("%Y%m%d_%H%M%S_%f")
    return f"{timestamp}（密码{PDF_PASSWORD}）.pdf"


def image_pdf(image: Image.Image) -> bytes:
    with BytesIO() as output:
        image.convert("RGB").save(output, format="PDF", resolution=144, quality=88)
        return output.getvalue()


def encrypted_pdf(writer: PdfWriter) -> bytes:
    writer.encrypt(user_password=PDF_PASSWORD, algorithm="AES-256")
    with BytesIO() as output:
        writer.write(output)
        return output.getvalue()
