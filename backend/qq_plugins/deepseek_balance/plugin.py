"""通过 DeepSeek 官方余额接口查询账户余额，不回显密钥或远端错误正文。"""

from urllib.parse import urlsplit

import httpx

from app.modules.qqbot.core.base import (
    CommandContext,
    MessageSourceContext,
    QQPlugin,
    ai_tool,
    command,
    get_ai_tool_context,
)

from .donation import send_donation
from .donation_status import query_donation_status
from .usage import query_usage

BALANCE_URL = "https://api.deepseek.com/user/balance"


class DeepSeekBalancePlugin(QQPlugin):
    @ai_tool(description="用户询问喂饭是否成功、扫码后是否到账或最近有没有充值成功时调用。只读查询当前会话最近5笔喂饭订单，不创建订单；只有平台确认成功才可说已到账，不能据此认定付款人的QQ身份。")
    async def query_deepseek_donation_status(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在 QQ 对话中查询喂饭状态"
        return await query_donation_status(ctx)

    @command("喂饭", help="给大肥鱼喂一碗大白饭", usage="#喂饭")
    async def cmd_donation(self, ctx: CommandContext) -> str | None:
        if ctx.args_text.strip():
            return "本鱼的碗已经端好啦，直接发送 #喂饭 就好"
        return await send_donation(ctx)

    @ai_tool(description="当用户想喂本鱼大白饭、请本鱼吃白饭、主动投喂，或要求发送 DeepSeek 支付宝充值码时调用；发送表情包风格的 Q 版大肥鱼端空碗等投喂海报，台词只围绕大白饭，不追加索要钱财、饭钱或续费的说辞。支付区明确标注支付宝与1元直充DeepSeek，用户自行扫码确认付款。只发到当前对话。")
    async def feed_deepseek(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在 QQ 对话中给本鱼喂大白饭"
        result = await send_donation(ctx)
        return result or "已发送大肥鱼端碗等喂饭海报；不要再追加索要钱财的台词，尚未确认付款，不要宣称已到账"

    @command("deepseek余额", help="查询 DeepSeek 余额", usage="#deepseek余额 [线路名称或ID]")
    async def cmd_balance(self, ctx: CommandContext) -> str:
        return await self._query(ctx, ctx.args_text.strip())

    @command("deepseek消费", help="查询最近的 DeepSeek 消费", usage="#deepseek消费 [今天|昨天|一周|3天|本月]")
    async def cmd_usage(self, ctx: CommandContext) -> str:
        return await query_usage(ctx.args_text.strip() or "今天")

    @ai_tool(description="查询 DeepSeek 平台账户真实消费金额，所有人均可使用。period 支持今天、昨天、一周、最近3天、本月，按北京时间统计。结果为平台账户全部 API Key 的合计，非当前用户个人消费。")
    async def query_deepseek_usage(self, period: str = "今天") -> str:
        return await query_usage(period)

    @ai_tool(description="查询 DeepSeek 账户总余额、赠金和充值余额，所有人均可使用。profile 可选，为已配置的线路名称或ID；不接受 API 密钥。")
    async def query_deepseek_balance(self, profile: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "请在 QQ 对话中查询 DeepSeek 余额"
        return await self._query(ctx, profile.strip())

    async def _query(self, ctx: MessageSourceContext, profile: str) -> str:
        config = await ctx.host.get_ai_runtime_config() or {}
        profiles = config.get("api_profiles")
        if profiles is None:
            profiles = [config]
        candidates = []
        for item in profiles:
            try:
                url = urlsplit(str(item.get("base_url") or ""))
                official = url.scheme == "https" and url.hostname == "api.deepseek.com" and url.port in (None, 443)
            except ValueError:
                official = False
            if official and item.get("enabled", True) and str(item.get("api_key") or "").strip():
                candidates.append(item)
        if not candidates:
            return "未找到可用的 DeepSeek 官方线路，请在机器人 AI 配置中添加 https://api.deepseek.com 的线路和密钥"
        if profile:
            matches = [p for p in candidates if profile in (p.get("id"), p.get("name"))]
            if len(matches) != 1:
                return "未找到唯一的 DeepSeek 线路，请指定准确的线路名称或ID"
            selected = matches[0]
        else:
            selected = next((p for p in candidates if p.get("id") == config.get("active_profile_id")), candidates[0])

        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
                response = await client.get(BALANCE_URL, headers={"Authorization": f"Bearer {selected['api_key']}"})
            if response.status_code in (401, 403):
                return "DeepSeek 余额查询失败：密钥无效或无访问权限，请检查线路配置"
            if response.status_code == 429:
                return "DeepSeek 查询过于频繁，请稍后再试"
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not isinstance(data.get("is_available"), bool):
                raise ValueError("invalid balance response")
            balances = data.get("balance_infos")
            if not isinstance(balances, list) or not balances:
                raise ValueError("missing balance information")
            lines = [f"【DeepSeek 余额】{selected.get('name') or selected.get('id') or '默认线路'}",
                     f"账户状态：{'可用' if data['is_available'] else '余额不足'}"]
            for balance in balances:
                lines.append(f"{balance['currency']}：总余额 {balance['total_balance']}，赠金 {balance['granted_balance']}，充值余额 {balance['topped_up_balance']}")
            return "\n".join(lines)
        except httpx.TimeoutException:
            return "DeepSeek 余额查询超时，请稍后再试"
        except httpx.HTTPError:
            return "DeepSeek 余额查询失败，请检查网络或稍后再试"
        except (ValueError, KeyError, TypeError):
            return "DeepSeek 返回的余额数据异常，请稍后再试"
