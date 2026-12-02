"""通过自建反代调用 Pixiv；凭证仅保存在本机 *.local 文件。"""

import asyncio
import json
import math
import os
import random
import re
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx

IMAGE_PATH = re.compile(r"/(?:c/[0-9]+x[0-9]+_[0-9]+/)?(?:img-master|img-original)/img/(?:[0-9]+/){6}([0-9]+)_p([0-9]+)(?:_master1200)?\.(?:jpg|jpeg|png|webp|gif)")
USER_AGENT = "PixivAndroidApp/5.0.234 (Android 11; Pixel 5)"
MIN_BOOKMARKS = 101
MIN_SHORT_SIDE = 768
MIN_LONG_SIDE = 1024
RANDOM_OFFSETS = range(30, 241, 30)
DRAFT_PATTERN = re.compile(r"落書き|らくがき|ラクガキ|ラフ|スケッチ|草稿|涂鸦|塗鴉|速写|\b(?:sketch(?:es)?|doodles?|rough|wip|unfinished)\b", re.I)


def quality_illustration(item: dict) -> bool:
    """使用真实作品元数据过滤；草稿仅按作者标题/标签识别。"""
    if item.get("type") != "illust":
        return False
    bookmarks, width, height = (item.get(key) for key in ("total_bookmarks", "width", "height"))
    if any(type(value) is not int for value in (bookmarks, width, height)):
        return False
    if bookmarks < MIN_BOOKMARKS or min(width, height) < MIN_SHORT_SIDE or max(width, height) < MIN_LONG_SIDE:
        return False
    tags = item.get("tags") or []
    labels = [str(item.get("title") or "")]
    for tag in tags if isinstance(tags, list) else []:
        if isinstance(tag, dict):
            labels.extend(str(tag.get(key) or "") for key in ("name", "translated_name"))
    return not DRAFT_PATTERN.search(" ".join(labels))


class PixivSource:
    def __init__(self, config_path: Path):
        self.path = config_path
        self.state = json.loads(config_path.read_text(encoding="utf-8"))
        self.base = str(self.state.get("proxy_url", "")).rstrip("/")
        parsed = urlsplit(self.base)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
            raise ValueError("invalid Pixiv proxy URL")
        if any(not self.state.get(key) for key in ("proxy_key", "client_id", "client_secret", "refresh_token")):
            raise ValueError("missing Pixiv credentials")
        self.client = httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False)
        self.lock = asyncio.Lock()

    async def close(self):
        await self.client.aclose()

    def headers(self):
        return {"X-Proxy-Key": self.state["proxy_key"], "User-Agent": USER_AGENT}

    async def token(self, rejected: str | None = None) -> str:
        async with self.lock:
            current = self.state.get("access_token", "")
            if current and float(self.state.get("expires_at", 0)) > time.time() + 180 and (rejected is None or rejected != current):
                return current
            response = await self.client.post(self.base + "/auth/token", headers=self.headers(), data={
                "client_id": self.state["client_id"],
                "client_secret": self.state["client_secret"],
                "grant_type": "refresh_token", "include_policy": "true",
                "refresh_token": self.state["refresh_token"],
            })
            response.raise_for_status()
            payload = response.json()
            token = payload.get("response", payload)
            if not isinstance(token, dict) or not token.get("access_token"):
                raise ValueError("Pixiv token refresh failed; login required")
            self.state.update(access_token=token["access_token"],
                              refresh_token=token.get("refresh_token") or self.state["refresh_token"],
                              expires_at=time.time() + int(token.get("expires_in", 3600)))
            # 临时文件以 0600 创建，刷新并替换后也不能扩大凭证文件权限。
            descriptor, name = tempfile.mkstemp(prefix=".pixiv-", suffix=".local", dir=self.path.parent)
            temporary = Path(name)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as out:
                    json.dump(self.state, out, ensure_ascii=False, indent=2)
                os.replace(temporary, self.path)
            finally:
                temporary.unlink(missing_ok=True)
            return self.state["access_token"]

    async def api(self, endpoint: str, params: dict) -> dict:
        access = await self.token()
        for attempt in range(3):
            try:
                response = await self.client.get(self.base + "/api" + endpoint, params=params,
                                                 headers={**self.headers(), "Authorization": "Bearer " + access})
                try:
                    payload = response.json()
                except ValueError:
                    response.raise_for_status()
                    raise ValueError("invalid Pixiv API response") from None
                error = payload.get("error") if isinstance(payload, dict) else None
                # Pixiv 可能在 HTTP 400 中返回 OAuth 错误；过期后只刷新重试一次。
                if attempt == 0 and (response.status_code == 401 or (error and re.search(r"oauth|access.?token", str(error), re.I))):
                    access = await self.token(rejected=access)
                    continue
                response.raise_for_status()
                if not isinstance(payload, dict) or error or not isinstance(payload.get("illusts"), list):
                    raise ValueError("invalid Pixiv illustration response")
                return payload
            except (httpx.HTTPError, ValueError):
                if attempt == 2:
                    raise
                await asyncio.sleep(attempt + 1)
        raise ValueError("Pixiv query failed")

    async def search(self, query: str, count: int, r18: int, recent) -> list[dict]:
        groups = ["(" + " OR ".join(tag.split("|")) + ")" if "|" in tag else tag for tag in query.split()]
        word = " ".join(groups)
        if r18 == 1:
            word = (word + " R-18").strip()
        endpoint = "/v1/search/illust"
        # 仅使用用户标签；收藏数通过作品元数据核验。
        params = {"word": word, "search_target": "partial_match_for_tags", "sort": "date_desc"}
        params["filter"] = "for_ios"
        if not query.strip() and r18 != 1:
            endpoint = "/v1/illust/recommended"
            params = {"content_type": "illust", "filter": "for_ios", "include_ranking_illusts": "true"}
        rows = []
        seen = set()
        recent = set(recent)
        offset = 0
        lookbacks = iter((7, 30, 90))
        end_date = None
        today = datetime.now(UTC).date()
        # 先从不同历史区间抽页，再用常规分页补足候选。
        random_offsets = random.sample(RANDOM_OFFSETS, 2) if count > 2 and endpoint == "/v1/search/illust" else []
        random_pages = [
            {"offset": page_offset, "end_date": (today - timedelta(days=days)).isoformat()}
            for page_offset, days in zip(random_offsets, random.sample(range(91, 366), len(random_offsets)), strict=True)
        ]
        clock = asyncio.get_running_loop().time
        deadline = clock() + 45
        for index in range(len(random_pages) + (9 if count > 2 else 3)):
            random_page = index < len(random_pages)
            page_params = {**params, "offset": offset}
            if end_date is not None:
                page_params["end_date"] = end_date
            if random_page:
                page_params.update(random_pages[index])
            try:
                async with asyncio.timeout_at(min(deadline, clock() + 6) if random_page else deadline):
                    payload = await self.api(endpoint, page_params)
            except (httpx.HTTPError, ValueError, TimeoutError):
                if random_page:
                    continue
                if rows:
                    break
                raise
            for item in payload["illusts"]:
                if not isinstance(item, dict) or not quality_illustration(item):
                    continue
                rating = item.get("x_restrict")
                if type(rating) is not int or rating not in (0, 1) or (r18 != 2 and rating != r18):
                    continue
                pid = item.get("id")
                urls = item.get("image_urls")
                original = urls.get("large", "") if isinstance(urls, dict) else ""
                if not isinstance(original, str):
                    continue
                parsed = urlsplit(original)
                match = IMAGE_PATH.fullmatch(parsed.path)
                if (parsed.scheme != "https" or parsed.netloc != "i.pximg.net" or parsed.query or parsed.fragment
                        or type(pid) is not int or pid <= 0 or not match or int(match[1]) != pid):
                    continue
                identifier = f"{pid}_p{match[2]}"
                if identifier in seen:
                    continue
                seen.add(identifier)
                user = item.get("user")
                rows.append({"id": identifier, "path": original, "source": f"https://www.pixiv.net/artworks/{pid}",
                             "title": str(item.get("title") or "插画")[:120],
                             "bookmarks": item["total_bookmarks"], "width": item["width"], "height": item["height"],
                             "author": str(user.get("name") or "未知作者")[:80] if isinstance(user, dict) else "未知作者"})
            fresh_count = sum(row["id"] not in recent for row in rows)
            if fresh_count >= max(20, count * 2):
                break
            if random_page:
                continue
            if payload.get("next_url") and (offset < 60 or fresh_count >= count or endpoint != "/v1/search/illust"):
                offset += 30
                continue
            if endpoint != "/v1/search/illust" or (not payload.get("next_url") and fresh_count >= count):
                break
            # 最新投稿往往还没有足够收藏，候选不足时回查同标签的较早作品。
            days = next(lookbacks, None)
            if days is None:
                break
            end_date = (today - timedelta(days=days)).isoformat()
            offset = 0
        # 优先高收藏候选，再按收藏数平方根加权、不放回抽样，避免每次固定返回同一批。
        pool = sorted(rows, key=lambda row: (row["id"] in recent, -row["bookmarks"]))[:max(20, count * 3)]
        return sorted(pool, key=lambda row: (row["id"] in recent,
                      -math.log(max(random.random(), 1e-12)) / math.sqrt(row["bookmarks"])))

    async def image(self, url: str, limit: int) -> bytes:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != "i.pximg.net" or parsed.query or parsed.fragment or not IMAGE_PATH.fullmatch(parsed.path):
            raise ValueError("invalid Pixiv image URL")
        async with self.client.stream("GET", self.base + "/image" + parsed.path, headers=self.headers()) as response:
            response.raise_for_status()
            if response.headers.get("content-type", "").split(";", 1)[0] not in {"image/jpeg", "image/png", "image/webp", "image/gif"}:
                raise ValueError("invalid image type")
            content = bytearray()
            async for chunk in response.aiter_bytes():
                if len(content) + len(chunk) > limit:
                    raise ValueError("image too large")
                content.extend(chunk)
            if not content:
                raise ValueError("empty image")
            return bytes(content)
