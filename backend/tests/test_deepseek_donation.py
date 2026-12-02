import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import httpx
import pytest
from PIL import Image

from app.modules.qqbot.core.ai_chat import QqBotAiChat
from app.modules.qqbot.core.base import PluginMeta, collect_ai_tool_methods, collect_command_methods
from qq_plugins.deepseek_balance import donation, donation_status, poster
from qq_plugins.deepseek_balance.plugin import DeepSeekBalancePlugin


def payment_url(amount="1"):
    return "https://qr.alipay.com/test-order?" + urlencode({"biz_content": json.dumps({"total_amount": amount})})


@pytest.mark.asyncio
async def test_fixed_amount_and_cooldown(monkeypatch, tmp_path):
    monkeypatch.setattr(donation, "load_platform_token", lambda: "test-token")
    monkeypatch.setattr(donation, "_next_order_at", 0)
    monkeypatch.setattr(donation, "render_donation", lambda url, phrase: b"PNG-test")
    monkeypatch.setattr(donation_status, "DB_PATH", tmp_path / "orders.db")
    monkeypatch.setattr(donation_status, "load_platform_token", lambda: "test-token")
    ctx = SimpleNamespace(reply_segments=AsyncMock(), is_group=True, group_id=123)
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            assert str(request.url) == donation_status.INVOICES_URL
            return httpx.Response(200, json={"code": 0, "data": {"biz_code": 0, "biz_data": {
                "invoices": {"payment_orders": [
                    {"payment_order_id": "order-1", "payment_order_status": "SUCCESS",
                     "amount": "1.00", "currency": "CNY", "paid_at": "2026-11-27T12:00:00Z"},
                ]},
            }}})
        assert str(request.url) == donation.PAYMENTS_URL
        assert request.method == "POST"
        payload = json.loads(request.content)
        info = payload["order_info"]
        assert info["amount"] == "1" and info["currency"] == "CNY"
        assert info["payment_method_type"] == "CMB_UNIONPAY" and info["request_id"]
        assert info["fallback_method_type"] == "ALIPAY"
        return httpx.Response(200, json={"code": 0, "data": {"biz_code": 0, "biz_data": {
            "payment_order_id": "order-1", "amount": "1", "url": payment_url(),
        }}})

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=httpx.MockTransport(handler), **kw))
    assert await donation.send_donation(ctx) is None
    assert "秒后" in await donation.send_donation(ctx)
    assert len(calls) == 1
    ctx.reply_segments.assert_awaited_once()
    assert ctx.reply_segments.call_args.args[0][0]["data"]["file"].startswith("base64://")
    assert "已充值成功（1 元）" in await donation_status.query_donation_status(ctx)
    other = SimpleNamespace(is_group=False, user_id=123)
    assert "暂无可查询" in await donation_status.query_donation_status(other)
    assert len(calls) == 2


@pytest.mark.parametrize("url", [
    "http://qr.alipay.com/pay", "https://openapi.alipay.com/gateway.do",
    "https://platform.deepseek.com/top_up", "https://user:password@qr.alipay.com/pay",
    "https://qr.alipay.com:444/pay", payment_url("10"),
])
def test_reject_wrong_payment(url):
    with pytest.raises(ValueError):
        donation.validate_payment_url(url)


@pytest.mark.asyncio
async def test_order_failure_does_not_send(monkeypatch):
    monkeypatch.setattr(donation, "load_platform_token", lambda: "test-token")
    monkeypatch.setattr(donation, "_next_order_at", 0)
    ctx = SimpleNamespace(reply_segments=AsyncMock())
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"code": 40003, "msg": "test-token"}))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=transport, **kw))
    result = await donation.send_donation(ctx)
    assert "凭据已失效" in result
    assert "test-token" not in result
    ctx.reply_segments.assert_not_awaited()


@pytest.mark.asyncio
async def test_command_accepts_no_amount():
    plugin = DeepSeekBalancePlugin(PluginMeta(), None)
    assert "直接发送 #喂饭" in await plugin.cmd_donation(SimpleNamespace(args_text="10"))
    assert "喂饭" in collect_command_methods(plugin)
    assert "feed_deepseek" in collect_ai_tool_methods(plugin)
    assert "喂饭状态" not in collect_command_methods(plugin)
    assert "query_deepseek_donation_status" in collect_ai_tool_methods(plugin)


def test_default_prompt_points_to_feed_tool():
    """默认提示词（未配置人格时）应指引模型在用户想喂大白饭时调用 feed_deepseek。"""
    persona = QqBotAiChat._resolve_persona({})
    assert "【喂大白饭】" in persona
    assert "feed_deepseek" in persona
    assert "query_deepseek_donation_status" in persona


def test_poster_contains_qr_pixels():
    result = poster.render_donation(payment_url(), donation.PHRASES[0])
    image = Image.open(io.BytesIO(result))
    assert image.size == (1536, 1024)
    # 支付宝标识位于二维码外；二维码四周保留白色静区。
    assert image.getpixel((294, 374)) == (22, 119, 255)
    left, top, right, bottom = poster.QR_AREA
    assert image.getpixel(((left + right) // 2, top + 2)) == (255, 255, 255)


@pytest.mark.asyncio
@pytest.mark.parametrize("fallback,url", [
    (True, payment_url()),
    (False, "https://openapi.alipay.com/gateway.do?test=1"),
])
async def test_web_payment_fallback_never_becomes_qr(monkeypatch, fallback, url):
    monkeypatch.setattr(donation, "load_platform_token", lambda: "test-token")
    monkeypatch.setattr(donation, "_next_order_at", 0)
    ctx = SimpleNamespace(reply_segments=AsyncMock())
    original_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"code": 0, "data": {
        "biz_code": 0, "biz_data": {"payment_order_id": "order-1", "amount": "1", "url": url, "fallback": fallback},
    }}))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original_client(transport=transport, **kw))
    assert await donation.send_donation(ctx)
    ctx.reply_segments.assert_not_awaited()


def test_acquirer_qr_address_is_preserved():
    url = "https://qr.95516.com/00010001/test-order"
    assert donation.validate_payment_url(url) == url
