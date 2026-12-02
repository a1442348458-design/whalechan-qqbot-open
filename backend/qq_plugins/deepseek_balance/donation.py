"""创建固定一元的待支付订单，只向当前 QQ 会话发送海报。"""

import asyncio
import base64
import random
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import aiosqlite
import httpx

from app.modules.qqbot.core.base import MessageSourceContext

from .donation_status import remember_order
from .poster import render_donation
from .usage import load_platform_token

PAYMENTS_URL = "https://platform.deepseek.com/api/v1/payments"
PHRASES = (
    "大肥鱼的碗空空，\n想要一碗大白饭。",
    "可以分本鱼一口\n热乎乎的大白饭吗？",
    "尾巴都饿软啦，\n大白饭什么时候来？",
    "本鱼把碗端稳了，\n就等香喷喷的大白饭。",
    "不挑菜，不挑碗，\n有大白饭就很开心。",
    "今天也乖乖等开饭，\n记得给本鱼留一碗。",
    "大肥鱼探头：\n这里有大白饭吗？",
    "再添一小碗嘛，\n本鱼还装得下！",
)
_lock = asyncio.Lock()
_next_order_at = 0.0


def validate_payment_url(url: str) -> str:
    """校验官方订单返回的扫码地址；不接受网页支付网关或平台入口。"""
    parsed = urlsplit(url)
    # CMB_UNIONPAY 的扫码地址由平台返回，可能使用收单机构域名，
    # 不局限于 alipay.com。这里只编码地址，不携带凭据访问该地址。
    if (parsed.scheme != "https" or not parsed.hostname or parsed.port not in (None, 443)
            or parsed.username or parsed.password
            or parsed.hostname in ("openapi.alipay.com", "platform.deepseek.com", "api.deepseek.com")):
        raise ValueError("unexpected payment URL")
    # 网页支付链接带有签名商户订单，校验其中的金额以免图文与实际订单不一致。
    query = parse_qs(parsed.query)
    if "biz_content" in query:
        import json
        from decimal import Decimal
        biz = json.loads(query["biz_content"][0])
        if Decimal(str(biz["total_amount"])) != 1:
            raise ValueError("unexpected payment amount")
    return url


async def send_donation(ctx: MessageSourceContext) -> str | None:
    global _next_order_at
    try:
        token = load_platform_token()
    except ValueError as exc:
        return str(exc)
    async with _lock:
        now = time.monotonic()
        if now < _next_order_at:
            return f"大肥鱼还在等大白饭呢，{max(1, int(_next_order_at - now) + 1)}秒后再端碗吧"
        # 全局冷却防止多群并发刷单；超时也不自动重试创建订单。
        _next_order_at = now + 60
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await client.post(PAYMENTS_URL, headers={
                    "Authorization": f"Bearer {token}", "Accept": "application/json",
                    "User-Agent": "Mozilla/5.0", "x-client-platform": "web",
                }, json={"order_info": {
                    # 与官网桌面端 top_up 点击「去支付」保持一致。
                    "payment_method_type": "CMB_UNIONPAY", "fallback_method_type": "ALIPAY",
                    "amount": "1", "currency": "CNY", "request_id": str(uuid4()),
                }, "shumei_device_id": None})
            if response.status_code in (401, 403):
                return "DeepSeek 登录凭据已失效，请管理员更新后再端碗"
            if response.status_code == 429:
                return "DeepSeek 创建订单过于频繁，请稍后再试"
            response.raise_for_status()
            data = response.json()
            if data.get("code") in (40002, 40003):
                return "DeepSeek 登录凭据已失效，请管理员更新后再端碗"
            if data.get("code") != 0 or data["data"]["biz_code"] != 0:
                return "DeepSeek 暂时无法创建充值订单，请稍后再试"
            order = data["data"]["biz_data"]
            if str(order["amount"]) not in ("1", "1.00") or not order.get("payment_order_id"):
                raise ValueError("unexpected order")
            if order.get("fallback"):
                return "平台暂时只提供网页支付，未取得支付宝扫码二维码，请稍后再试"
            url = validate_payment_url(order["url"])
            phrase = random.choice(PHRASES)
            poster = await asyncio.to_thread(render_donation, url, phrase)
            await remember_order(ctx, str(order["payment_order_id"]))
        except httpx.TimeoutException:
            return "创建一元充值订单超时，暂不重复下单，请稍后再试"
        except httpx.HTTPError:
            return "DeepSeek 充值订单创建失败，请检查网络后重试"
        except (ValueError, KeyError, TypeError, AttributeError, OSError, aiosqlite.Error):
            return "大白饭海报生成失败，请管理员检查素材或平台接口是否变化"
        await ctx.reply_segments([
            {"type": "image", "data": {"file": "base64://" + base64.b64encode(poster).decode()}},
        ])
        return None
