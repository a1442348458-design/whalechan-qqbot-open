import asyncio
import json
import os
import time

import httpx
import pytest

from qq_plugins.pictures.pixiv_source import PixivSource, quality_illustration


def illustration(pid=123, **changes):
    return {"id": pid, "title": "风景", "user": {"name": "画师"}, "x_restrict": 0,
            "illust_ai_type": 1, "type": "illust", "total_bookmarks": 3000, "width": 1200, "height": 1600, "tags": [{"name": "女の子"}], "image_urls": {
                "large": f"https://i.pximg.net/c/600x1200_90/img-master/img/2026/01/01/00/00/00/{pid}_p0_master1200.jpg"}, **changes}


@pytest.fixture
async def source(tmp_path):
    path = tmp_path / "pixiv.local"
    path.write_text(json.dumps({"proxy_url": "https://proxy.example", "proxy_key": "test-key",
                               "client_id": "test-client", "client_secret": "test-secret",
                               "refresh_token": "old-refresh", "access_token": "old-access", "expires_at": 0}))
    instance = PixivSource(path)
    await instance.client.aclose()
    yield instance
    await instance.close()


async def test_concurrent_refresh_is_shared_and_rotated_token_survives_restart(source):
    calls = []

    async def handle(request):
        calls.append(request)
        assert request.url.path == "/auth/token"
        assert request.headers["x-proxy-key"] == "test-key"
        assert b"client_id=test-client" in request.content
        assert b"client_secret=test-secret" in request.content
        assert b"refresh_token=old-refresh" in request.content
        await asyncio.sleep(0)
        return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600})

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    assert await asyncio.gather(*(source.token() for _ in range(5))) == ["new-access"] * 5
    assert len(calls) == 1
    assert json.loads(source.path.read_text())["refresh_token"] == "new-refresh"
    assert not list(source.path.parent.glob(".pixiv-*.local"))
    if os.name != "nt":
        assert source.path.stat().st_mode & 0o777 == 0o600
    restarted = PixivSource(source.path)
    try:
        assert await restarted.token() == "new-access"
    finally:
        await restarted.close()


async def test_oauth_400_refreshes_once_then_retries_search(source):
    source.state["expires_at"] = time.time() + 3600
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path == "/auth/token":
            return httpx.Response(200, json={"response": {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600}})
        if request.headers["authorization"] == "Bearer old-access":
            return httpx.Response(400, json={"error": {"message": "OAuth invalid access token"}})
        assert request.url.params["word"] == "(白发 OR 银发) 蓝眼"
        return httpx.Response(200, json={"illusts": [illustration()], "next_url": None})

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    rows = await source.search("白发|银发 蓝眼", 1, 0, [])
    assert rows[0]["id"] == "123_p0"
    assert calls == ["/api/v1/search/illust", "/auth/token", "/api/v1/search/illust"]


async def test_default_search_includes_ai_and_filters_ratings_hosts_and_duplicates(source):
    source.state["expires_at"] = time.time() + 3600

    def handle(request):
        assert request.url.path == "/api/v1/illust/recommended"
        assert "word" not in request.url.params
        return httpx.Response(200, json={"illusts": [illustration(), illustration(), illustration(124, x_restrict=1),
            illustration(125, x_restrict=2), illustration(126, illust_ai_type=2), illustration(127, x_restrict=None),
            illustration(128, image_urls={"large": "https://evil.example/128.jpg"})]})

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    assert {row["id"] for row in await source.search("", 3, 0, [])} == {"123_p0", "126_p0"}


async def test_tag_search_looks_back_when_recent_works_fail_quality(source):
    source.state["expires_at"] = time.time() + 3600
    calls = []

    def handle(request):
        calls.append(request)
        assert request.url.params["word"] == "風景"
        if "end_date" not in request.url.params:
            return httpx.Response(200, json={"illusts": [illustration(total_bookmarks=1)]})
        assert request.url.params["offset"] == "0"
        return httpx.Response(200, json={"illusts": [illustration()]})

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    assert len(await source.search("風景", 1, 0, [])) == 1
    assert len(calls) == 2


async def test_image_uses_proxy_without_pixiv_token_and_rejects_external_urls(source):
    def handle(request):
        assert request.url.host == "proxy.example"
        assert request.url.path.startswith("/image/c/600x1200_90/img-master/")
        assert "authorization" not in request.headers
        assert request.headers["x-proxy-key"] == "test-key"
        return httpx.Response(200, content=b"image", headers={"content-type": "image/jpeg"})

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    assert await source.image(illustration()["image_urls"]["large"], 100) == b"image"
    with pytest.raises(ValueError):
        await source.image("https://i.pximg.net.evil.example/img-master/a.jpg", 100)
    with pytest.raises(ValueError, match="too large"):
        await source.image(illustration()["image_urls"]["large"], 2)


async def test_revoked_refresh_does_not_overwrite_saved_credentials(source):
    source.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(400, json={"error": "invalid_grant"})))
    original = source.path.read_bytes()
    with pytest.raises(httpx.HTTPStatusError):
        await source.token()
    assert source.path.read_bytes() == original


async def test_ten_images_try_random_pages_then_fill_with_normal_pagination(source, monkeypatch):
    source.state["expires_at"] = time.time() + 3600
    offsets = []
    historical_offsets = []
    monkeypatch.setattr("qq_plugins.pictures.pixiv_source.random.sample", lambda population, count: list(population)[-count:])

    def handle(request):
        offset = int(request.url.params["offset"])
        if "end_date" in request.url.params:
            historical_offsets.append(offset)
            return httpx.Response(200, json={"illusts": [illustration(1000)]})
        offsets.append(offset)
        return httpx.Response(200, json={"illusts": [illustration(123 + offset + i) for i in range(6)],
                                         "next_url": "https://app-api.pixiv.net/v1/search/illust?offset=30"})

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    rows = await source.search("风景", 10, 0, ["1000_p0"])
    assert len(rows) == 25
    assert len({row["id"] for row in rows}) == 25
    assert rows[-1]["id"] == "1000_p0"
    assert historical_offsets == [210, 240]
    assert offsets == [0, 30, 60, 90]


@pytest.mark.parametrize("changes", [
    {"total_bookmarks": 100}, {"total_bookmarks": 99}, {"total_bookmarks": None}, {"total_bookmarks": True},
    {"width": 767}, {"width": 900, "height": 900}, {"height": None},
    {"type": "manga"}, {"type": "ugoira"},
    {"title": "人物草稿"}, {"tags": [{"name": "女の子"}, {"name": "落書き"}]},
    {"tags": [{"name": "女の子"}, {"name": "other", "translated_name": "sketch"}]},
])
def test_default_quality_filters_reject_unqualified_works(changes):
    assert not quality_illustration(illustration(**changes))


def test_default_quality_filters_include_threshold_and_both_orientations():
    assert quality_illustration(illustration(total_bookmarks=101, width=768, height=1024))
    assert quality_illustration(illustration(total_bookmarks=101, width=1024, height=768))


async def test_low_bookmark_work_is_rejected_even_with_popularity_tag(source):
    source.state["expires_at"] = time.time() + 3600
    source.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
        "illusts": [illustration(total_bookmarks=10, tags=[{"name": "女の子"}, {"name": "1000users入り"}])]})))
    assert await source.search("风景", 1, 0, []) == []


async def test_sampling_prefers_bookmarks_and_keeps_recent_works_last(source, monkeypatch):
    source.state["expires_at"] = time.time() + 3600
    monkeypatch.setattr("qq_plugins.pictures.pixiv_source.random.random", lambda: 0.5)
    source.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
        "illusts": [illustration(123, total_bookmarks=1000), illustration(124, total_bookmarks=10000),
                    illustration(125, total_bookmarks=50000)]})))
    rows = await source.search("风景", 1, 0, ["125_p0"])
    assert [row["id"] for row in rows] == ["124_p0", "123_p0", "125_p0"]


@pytest.mark.parametrize("tags", [[], [{"name": "風景"}], [{"name": "男の子"}], [{"name": "女の子"}, {"name": "男の子"}]])
@pytest.mark.parametrize("ai_type", [1, 2])
def test_quality_allows_ai_and_any_subject(tags, ai_type):
    assert quality_illustration(illustration(tags=tags, illust_ai_type=ai_type))


async def test_search_includes_scenery_and_mixed_cast(source):
    source.state["expires_at"] = time.time() + 3600
    source.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={
        "illusts": [illustration(123, tags=[{"name": "風景"}]),
                    illustration(124, tags=[{"name": "女の子"}, {"name": "男の子"}]), illustration(125)]})))
    rows = await source.search("", 10, 0, [])
    assert {row["id"] for row in rows} == {"123_p0", "124_p0", "125_p0"}


async def test_twenty_images_look_back_even_when_recent_pages_have_some_candidates(source):
    source.state["expires_at"] = time.time() + 3600
    calls = []

    def handle(request):
        offset = int(request.url.params["offset"])
        older = "end_date" in request.url.params
        calls.append((older, offset))
        if len(calls) <= 2:
            return httpx.Response(200, json={"illusts": []})
        start = (1000 if older else 100) + offset
        count = 20 if older else 2
        return httpx.Response(200, json={
            "illusts": [illustration(start + i) for i in range(count)],
            "next_url": "has-next-page",
        })

    source.client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    rows = await source.search("风景", 20, 0, [])
    assert len({row["id"] for row in rows}) >= 40
    assert calls[2:6] == [(False, 0), (False, 30), (False, 60), (True, 0)]
