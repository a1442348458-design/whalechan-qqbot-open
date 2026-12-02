"""Q 版大肥鱼端碗等大白饭海报，支付宝标识在二维码静区之外。"""

import io
from pathlib import Path

import qrcode
from PIL import Image, ImageDraw, ImageFont

from app.config.path_conf import BASE_DIR

ART_PATH = Path(__file__).parent / "data" / "donation_scene_v3.png"
QR_AREA = (220, 434, 668, 810)


def _font(size: int) -> ImageFont.FreeTypeFont:
    paths = [BASE_DIR / "qq_plugins/petpet/data/fonts/MiSans-Bold.ttf",
             Path("C:/Windows/Fonts/msyhbd.ttc"),
             Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")]
    for path in paths:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise OSError("Chinese font unavailable")


def render_donation(payment_url: str, phrase: str) -> bytes:
    with Image.open(ART_PATH) as source:
        canvas = source.convert("RGB")
    if canvas.size != (1536, 1024):
        raise ValueError("Donation scene dimensions changed; QR placement needs updating")
    draw = ImageDraw.Draw(canvas)
    # 原画中的对白框与角色手持牌共同构成场景，不再额外拼接信息卡片。
    for index, line in enumerate(phrase.splitlines()):
        draw.text((450, 64 + 54*index), line, anchor="mt", font=_font(40), fill="#294876")
    draw.text((450, 181), "本鱼只是想吃大白饭…", anchor="mt", font=_font(24), fill="#667C9D")
    # 明显的蓝底白「支」图标与支付方式，置于码外，避免破坏识别。
    draw.rounded_rectangle((288, 349, 352, 413), radius=12, fill="#1677FF")
    draw.text((320, 351), "支", anchor="mt", font=_font(52), fill="white")
    draw.text((373, 357), "支付宝", font=_font(40), fill="#1677FF")
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4, box_size=1)
    qr.add_data(payment_url)
    qr.make(fit=True)
    # 使用整数模块尺寸，不插值缩放、不贴logo、不覆盖二维码。
    left, top, right, bottom = QR_AREA
    width, height = right-left, bottom-top
    draw.rectangle((left, top, right, bottom), fill="white")
    qr.box_size = max(1, min(width, height) // (qr.modules_count + 8))
    code = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    if code.width > width or code.height > height:
        raise ValueError("Payment code exceeds signboard")
    canvas.paste(code, (left+(width-code.width)//2, top+(height-code.height)//2))
    draw.text((444, 819), "1 元直充 DeepSeek · 15 分钟内有效", anchor="mt", font=_font(21), fill="#667C9D")
    output = io.BytesIO()
    canvas.save(output, "PNG", optimize=True)
    return output.getvalue()
