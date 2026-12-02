from io import BytesIO

import httpx
from PIL import Image

from qq_plugins.deer_calendar import avatars
from qq_plugins.deer_calendar.copy import GUARD_QUESTIONS
from qq_plugins.deer_calendar.preview import generate


def test_complete_gallery_and_winner_visual_changes_sides(tmp_path):
    count = generate(tmp_path)
    assert count >= 26
    assert count == len(list(tmp_path.glob("[0-9][0-9]-*.png")))
    for path in tmp_path.glob("*.png"):
        with Image.open(path) as image:
            assert image.format == "PNG" and image.width >= 1000 and image.height >= 460
    with Image.open(tmp_path / "06-duel-left-wins.png") as left, Image.open(tmp_path / "07-duel-right-wins.png") as right:
        assert left.getpixel((80, 230)) == (255, 240, 212)  # 左侧胜利金色
        assert right.getpixel((80, 230)) == (238, 232, 248)  # 同一位置换成落败紫色
    assert (tmp_path / "deer-image-examples.zip").is_file()
    assert all("确认" not in question for question in GUARD_QUESTIONS)
    assert "无需回复" in (tmp_path / "gallery.html").read_text(encoding="utf-8")


def test_duel_card_shows_only_result_and_changes(monkeypatch):
    from qq_plugins.deer_calendar import cards

    drawn = []
    original = cards.text

    def capture(draw, xy, value, *args, **kwargs):
        drawn.append(str(value))
        return original(draw, xy, value, *args, **kwargs)

    monkeypatch.setattr(cards, "text", capture)
    player = {"user_id": 1, "nickname": "甲"}
    opponent = {"user_id": 2, "nickname": "乙"}
    result = {"attacker": player, "defender": opponent, "winner_id": 1,
              "gain": 80, "loss": 100, "seconds": 120}
    avatar = Image.new("RGB", (100, 100), "white")
    cards.render_duel(result, avatar, avatar)
    assert {"甲", "乙", "胜利 · WIN", "落败 · LOSE", "+0.80 cm", "-1.00 cm"} <= set(drawn)
    assert all(not any(word in item for word in ("冷却", "恢复", "当前", "秒", "随机")) for item in drawn)


async def test_avatar_failure_falls_back_and_success_is_cached(monkeypatch):
    client_class = httpx.AsyncClient
    monkeypatch.setattr(avatars.httpx, "AsyncClient", lambda **kwargs: client_class(
        transport=httpx.MockTransport(lambda request: httpx.Response(503)), **kwargs))
    result = await avatars.avatar(100001, "甲")
    assert result.size == (256, 256)
    content = BytesIO()
    Image.new("RGB", (64, 64), "#123456").save(content, "PNG")
    requests = []

    def success(request):
        requests.append(request)
        return httpx.Response(200, content=content.getvalue())

    monkeypatch.setattr(avatars.httpx, "AsyncClient", lambda **kwargs: client_class(
        transport=httpx.MockTransport(success), **kwargs))
    await avatars.avatar(100002, "乙")
    cached = await avatars.avatar(100002, "乙")
    assert cached.getpixel((0, 0)) == (18, 52, 86) and len(requests) == 1
    avatars._cache.clear()
