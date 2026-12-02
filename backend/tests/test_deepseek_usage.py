from datetime import datetime

import httpx
import pytest

from qq_plugins.deepseek_balance import usage


@pytest.mark.parametrize("period,first,last", [
    ("今天", "2026-11-13", "2026-11-14"),
    ("昨天", "2026-11-12", "2026-11-13"),
    ("3天", "2026-11-11", "2026-11-14"),
    ("最近3天", "2026-11-11", "2026-11-14"),
    ("一周", "2026-11-07", "2026-11-14"),
    ("本周", "2026-11-09", "2026-11-14"),
    ("本月", "2026-11-01", "2026-11-14"),
])
def test_period_boundaries(period, first, last):
    _, start, end = usage.period_range(period, datetime(2026, 11, 13, 17, 23, tzinfo=usage.BEIJING))
    assert start.isoformat() == first + "T00:00:00+08:00"
    assert end.isoformat() == last + "T00:00:00+08:00"


@pytest.mark.parametrize("period", ["0天", "367天", "一年", "-3天"])
def test_invalid_period(period):
    with pytest.raises(ValueError):
        usage.period_range(period)


@pytest.mark.asyncio
async def test_cost_request_sum_and_cache(monkeypatch):
    monkeypatch.setattr(usage.settings, "DEEPSEEK_PLATFORM_TOKEN", "Bearer test-token")
    usage._cache.clear()
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["Authorization"] == "Bearer test-token"
        assert request.url.params["tz"] == "28800"
        start, end = int(request.url.params["start"]), int(request.url.params["end"])
        assert (start + 28800) % 86400 == (end + 28800) % 86400 == 0
        return httpx.Response(200, json={"code": 0, "data": {"biz_code": 0, "biz_data": {"data": [
            {"currency": "CNY", "series": [
                {"buckets": [{"time": start, "cost": "0.1"}, {"time": start + 3600, "cost": "0.2"},
                             {"time": end, "cost": "999"}]},
            ], "function_series": [{"buckets": [{"time": start, "cost": "0.01"}]}]},
        ]}}})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    result = await usage.query_usage("3天")
    assert "0.310000 CNY" in result
    assert "test-token" not in result
    assert await usage.query_usage("3天") == result
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("payload,expected", [
    ({"code": 40003, "msg": "test-token"}, "凭据已失效"),
    ({"code": 0, "data": {"biz_code": 1, "biz_msg": "INVALID_PARAM"}}, "拒绝消费查询"),
    ({"code": 0, "data": {"biz_code": 0, "biz_data": {}}}, "数据格式异常"),
])
async def test_usage_errors(monkeypatch, payload, expected):
    usage._cache.clear()
    monkeypatch.setattr(usage.settings, "DEEPSEEK_PLATFORM_TOKEN", "test-token")
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=transport, **kw))
    result = await usage.query_usage()
    assert expected in result
    assert "test-token" not in result
