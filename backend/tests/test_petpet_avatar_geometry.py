"""对照上游的整图透视投影、圆形裁剪后缩放语义。"""

import pytest
from PIL import Image, ImageDraw

from app.modules.qqbot.petpet.service import renderer
from qq_plugins.petpet.plugin import PetpetPlugin, _deform


@pytest.mark.parametrize("size", [32, 640])
def test_deform_maps_entire_avatar_to_destination(size):
    avatar = Image.new("RGBA", (size, size), "red")
    ImageDraw.Draw(avatar).rectangle((size // 2, size // 2, size, size), fill="blue")
    image, offset = _deform(avatar, [[0, 0], [0, 120], [80, 100], [80, 20], [50, 10]])
    assert image.size == (80, 120)
    assert offset == (50, 10)
    assert image.getpixel((10, 20)) == (255, 0, 0, 255)
    assert image.getpixel((65, 85)) == (0, 0, 255, 255)
    assert image.getpixel((70, 5))[3] == 0


def test_round_avatar_is_stretched_after_clipping():
    avatar = Image.new("RGBA", (100, 100), "blue")
    frame = PetpetPlugin._apply_avatar(
        Image.new("RGBA", (250, 300)),
        {"pos": [90, 90, 105, 150], "round": True},
        0, True, avatar, avatar,
    )
    assert frame.getpixel((142, 230)) == (0, 0, 255, 255)
    assert frame.getpixel((90, 90))[3] == 0


@pytest.mark.parametrize("key", ["worship", "acclaim", "bite"])
def test_real_templates_preserve_avatar_across_input_sizes(key):
    plugin = renderer()
    cfg = plugin._templates[key]["avatar"][0]
    for index in range(len(list((plugin._data / key).glob("*.png")))):
        outputs = []
        for size in (32, 640):
            avatar = Image.new("RGBA", (size, size), "blue")
            frame = PetpetPlugin._apply_avatar(
                Image.new("RGBA", (640, 640)), cfg, index, True, avatar, avatar,
            )
            outputs.append(frame)
        # 变形不应依赖源头像大小；圆形抗锯齿只允许边缘有少量差异。
        areas = [sum(frame.getchannel("A").histogram()[129:]) for frame in outputs]
        assert abs(areas[0] - areas[1]) <= max(20, areas[1] * 0.03)
        if key == "bite":
            assert bool(areas[0]) == (index < 6)
        else:
            assert areas[0] > 5000
