"""平台费用查询：整日边界、北京时间、Decimal 汇总，不保留响应中的密钥信息。"""

import asyncio
import hashlib
import re
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import httpx

from app.config.path_conf import BASE_DIR
from app.config.setting import settings
from app.utils.crypto_util import CryptoUtil

USAGE_URL = "https://platform.deepseek.com/api/v0/usage/by_api_key/cost"
BEIJING = timezone(timedelta(hours=8))
_cache: dict[tuple[str, int, int], tuple[float, str]] = {}
_lock = asyncio.Lock()


def period_range(period: str, now: datetime | None = None) -> tuple[str, datetime, datetime]:
    """近 N 天包含今天；接口要求 start/end 对齐当地零点。"""
    now = (now or datetime.now(BEIJING)).astimezone(BEIJING)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = today + timedelta(days=1)
    text = re.sub(r"\s+", "", period) or "今天"
    if text in ("今天", "今日"):
        return "今天", today, end
    if text in ("昨天", "昨日"):
        return "昨天", today - timedelta(days=1), today
    if text == "本月":
        return "本月", today.replace(day=1), end
    if text in ("一周", "近一周", "最近一周", "本周"):
        if text == "本周":
            return "本周", today - timedelta(days=today.weekday()), end
        return "近7天", today - timedelta(days=6), end
    match = re.fullmatch(r"(?:最近|近)?([0-9]{1,3})天", text)
    if match and 1 <= int(match[1]) <= 366:
        days = int(match[1])
        return f"近{days}天", today - timedelta(days=days - 1), end
    raise ValueError("支持：今天、昨天、一周、本周、本月、3天或最近3天（1–366天）")


def format_usage(data: dict, label: str, start: datetime, end: datetime) -> str:
    biz = data["data"]["biz_data"]
    rows = biz["data"]
    if not isinstance(rows, list):
        raise ValueError("invalid cost data")
    totals: dict[str, Decimal] = {}
    start_ts, end_ts = int(start.timestamp()), int(end.timestamp())
    for row in rows:
        currency = row["currency"]
        if currency not in ("CNY", "USD"):
            raise ValueError("invalid currency")
        total = Decimal(0)
        # 平台搜索/抓取等功能费单独存于 function_series，需与模型费用一起汇总。
        for series in [*row.get("series", []), *row.get("function_series", [])]:
            for bucket in series["buckets"]:
                if start_ts <= int(bucket["time"]) < end_ts:
                    cost = Decimal(bucket["cost"])
                    if not cost.is_finite() or cost < 0:
                        raise ValueError("invalid cost")
                    total += cost
        totals[currency] = totals.get(currency, Decimal(0)) + total
    lines = [f"【DeepSeek {label}消费】", "范围：" + start.strftime("%Y-%m-%d") + " 至 " +
             (end - timedelta(days=1)).strftime("%Y-%m-%d") + "（北京时间）"]
    if totals:
        lines.extend(f"消费金额：{amount:.6f} {currency}" for currency, amount in totals.items())
    else:
        lines.append("平台返回该时段无消费记录")
    lines.append("统计平台账户全部 API Key；当天费用截至平台已入账数据。")
    return "\n".join(lines)


def load_platform_token() -> str:
    """读取共享平台凭据；异常仅携带可公开的配置提示。"""
    token = settings.DEEPSEEK_PLATFORM_TOKEN.strip()
    if not token:
        token_file = BASE_DIR / "data" / "deepseek_balance" / "platform_token.enc"
        try:
            if token_file.exists():
                token = CryptoUtil.decrypt(token_file.read_text(encoding="utf-8").strip()).strip()
        except (OSError, ValueError, RuntimeError):
            raise ValueError("DeepSeek 平台登录凭据无法读取，请管理员重新配置") from None
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise ValueError("尚未配置 DeepSeek 平台登录凭据，请管理员设置 DEEPSEEK_PLATFORM_TOKEN（非 API Key）")
    return token


async def query_usage(period: str = "今天") -> str:
    try:
        label, start, end = period_range(period)
        token = load_platform_token()
    except ValueError as exc:
        return str(exc)
    key = (hashlib.sha256(token.encode()).hexdigest(), int(start.timestamp()), int(end.timestamp()))
    async with _lock:
        cached = _cache.get(key)
        if cached and time.monotonic() < cached[0]:
            return cached[1]
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
                response = await client.get(USAGE_URL, params={"start": key[1], "end": key[2], "tz": 28800}, headers={
                    "Authorization": f"Bearer {token}", "Accept": "application/json",
                    "User-Agent": "Mozilla/5.0", "x-client-platform": "web",
                })
            if response.status_code in (401, 403):
                return "DeepSeek 平台登录凭据已失效，请管理员更新 DEEPSEEK_PLATFORM_TOKEN"
            if response.status_code == 429:
                return "DeepSeek 消费查询过于频繁，请稍后再试"
            response.raise_for_status()
            data = response.json()
            if data.get("code") in (40002, 40003):
                return "DeepSeek 平台登录凭据已失效，请管理员更新 DEEPSEEK_PLATFORM_TOKEN"
            if data.get("code") != 0 or data["data"].get("biz_code") != 0:
                return "DeepSeek 平台拒绝消费查询，请稍后再试或检查登录凭据及接口是否变化"
            result = format_usage(data, label, start, end)
        except httpx.TimeoutException:
            return "DeepSeek 消费查询超时，请稍后再试"
        except httpx.HTTPError:
            return "DeepSeek 消费查询失败，请检查网络或稍后再试"
        except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation):
            return "DeepSeek 消费数据格式异常，平台接口可能已变化，请稍后再试"
        if len(_cache) >= 128:
            _cache.clear()
        _cache[key] = (time.monotonic() + 60, result)
        return result
