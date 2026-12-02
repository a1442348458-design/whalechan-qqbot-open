"""使用 DeepSeek 账单确认当前会话的喂饭订单。"""

from decimal import Decimal, InvalidOperation

import aiosqlite
import httpx

from app.config.path_conf import BASE_DIR
from app.modules.qqbot.core.base import MessageSourceContext

from .usage import load_platform_token

DB_PATH = BASE_DIR / "data/deepseek_balance/donation_orders.db"
INVOICES_URL = "https://platform.deepseek.com/auth-api/v0/users/get_all_invoice"
CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS donation_orders (
    id INTEGER PRIMARY KEY,
    conversation TEXT NOT NULL,
    order_id TEXT NOT NULL UNIQUE
)
"""


def conversation_key(ctx: MessageSourceContext) -> str:
    identifier = ctx.group_id if ctx.is_group else ctx.user_id
    if not identifier:
        raise ValueError("missing conversation ID")
    return f"{'group' if ctx.is_group else 'private'}:{identifier}"


async def remember_order(ctx: MessageSourceContext, order_id: str) -> None:
    key = conversation_key(ctx)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(CREATE_TABLE)
        await db.execute("INSERT OR IGNORE INTO donation_orders (conversation, order_id) VALUES (?, ?)", (key, order_id))
        await db.commit()


def _status(order: dict | None) -> str:
    if order is None:
        return "平台账单尚未列出，无法确认"
    status = order.get("payment_order_status")
    if not isinstance(status, str):
        return "平台状态未识别，无法确认"
    if status == "SUCCESS":
        if order.get("refunded") is True:
            return "已退款"
        try:
            if order.get("paid_at") and order.get("currency") == "CNY" and Decimal(str(order.get("amount"))) == 1:
                return "已充值成功（1 元）"
        except InvalidOperation:
            pass
        return "平台账单信息不完整，无法确认"
    return {
        "CREATED": "待支付",
        "PENDING": "处理中，尚未确认到账",
        "FAILED": "支付失败",
        "EXPIRED": "订单已过期",
        "REFUNDED": "已退款",
        "CHARGEBACK": "款项已撤回",
    }.get(status, "平台状态未识别，无法确认")


async def query_donation_status(ctx: MessageSourceContext) -> str:
    try:
        key = conversation_key(ctx)
        if not DB_PATH.is_file():
            return "当前会话暂无可查询的喂饭订单。"
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT order_id FROM donation_orders WHERE conversation = ? ORDER BY id DESC LIMIT 5", (key,),
            ) as cursor:
                order_ids = [row[0] for row in await cursor.fetchall()]
        if not order_ids:
            return "当前会话暂无可查询的喂饭订单。"
        token = load_platform_token()
    except (OSError, ValueError, aiosqlite.Error):
        return "无法读取喂饭记录或 DeepSeek 登录配置，请联系管理员。"

    try:
        async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
            response = await client.get(INVOICES_URL, headers={
                "Authorization": f"Bearer {token}", "Accept": "application/json",
                "User-Agent": "Mozilla/5.0", "x-client-platform": "web",
            })
        response.raise_for_status()
        payload = response.json()
        if payload["code"] != 0 or payload["data"]["biz_code"] != 0:
            return "DeepSeek 账单暂不可用，无法确认充值状态。"
        orders = payload["data"]["biz_data"]["invoices"]["payment_orders"]
        if not isinstance(orders, list):
            raise ValueError("invalid payment orders")
        matched = {row["payment_order_id"]: row for row in orders if row["payment_order_id"] in order_ids}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return "DeepSeek 账单暂不可用，无法确认充值状态。"

    lines = [f"{index}. {_status(matched.get(order_id))}" for index, order_id in enumerate(order_ids, 1)]
    return "\n".join(["当前会话近期喂饭订单（最新在前）", *lines, "账单只确认订单结果，无法识别扫码者的 QQ 身份。"])
