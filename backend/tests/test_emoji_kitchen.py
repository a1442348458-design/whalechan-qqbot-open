from pathlib import Path

from qq_plugins.emoji_kitchen.plugin import _extract
from qq_plugins.emoji_kitchen.reader import KitchenReader


def test_reader_uses_arnav_ekbf_data():
    reader = KitchenReader(Path(__file__).parents[1] / "qq_plugins/emoji_kitchen/data/data.ekbf")
    assert reader.lookup("😀", "😂") == ("1f600", "1f602", "20201001")
    assert reader.lookup("A", "😀") is None


def test_extract_only_accepts_two_emoji_tokens():
    assert _extract("😀😂") == ["😀", "😂"]
    assert _extract("😀️ 😂") == ["😀️", "😂"]
    assert _extract("你好😀😂") == ["😀", "😂"]
