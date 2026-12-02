"""把免费活动资料整理成适合群聊阅读的中文文本。"""

import re
from html.parser import HTMLParser


class _StoreText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"br", "p", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"p", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(value: str) -> str:
    parser = _StoreText()
    parser.feed(value)
    parser.close()
    return "\n".join(line.strip() for line in "".join(parser.parts).splitlines() if line.strip())


def without_urls(text: str) -> str:
    text = re.sub(r"\[([^\]\n]+)\]\(https?://[^)\n]+\)", r"\1", text, flags=re.IGNORECASE)
    return re.sub(r"https?://[^\s<>，。！？；、）】》]+", "", text, flags=re.IGNORECASE).strip()


def is_chinese(text: str) -> bool:
    # 允许 Steam 等专有名词，同时排除只夹杂少量汉字的外语说明。
    han = len(re.findall(r"[\u3400-\u9fff]", text))
    other = sum(char.isalpha() for char in text) - han
    return han > 0 and han >= other and not re.search(r"[\u3040-\u30ff\uac00-\ud7af]|\b(?:[A-Za-z]+ +){4}[A-Za-z]+\b", text)


def game_title(title: str) -> str:
    return re.sub(
        r"\s*(?:[（(]\s*(?:Steam|Epic Games(?: Store)?)\s*[）)]\s*)?(?:(?:Steam\s+)?(?:Key\s+)?Giveaways?|免费领取)\s*$",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip() or title


def title_key(title: str) -> str:
    return "".join(char for char in title.casefold() if char.isalnum())
