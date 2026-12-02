"""Steam 第一版：命令、AI 工具和可热重载的提醒循环。"""

import asyncio
from contextlib import suppress

from app.core.exceptions import CustomException
from app.core.logger import logger
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.steam.schema import SteamPushKind, SteamWatchCreate
from app.modules.qqbot.steam.service import SteamService, money


class SteamPlugin(QQPlugin):
    async def on_load(self):
        self._task = asyncio.create_task(self._loop())

    async def on_unload(self):
        if getattr(self, "_task", None):
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    def allowed(self, row: dict) -> bool:
        loaded = self.context.host.plugins.get(self.meta.name)
        if loaded is None or not loaded.enabled:
            return False
        access = AccessService.instance()
        kwargs = {"group_id": row["group_id"], "user_id": row["owner_id"]}
        return not access.is_globally_blocked(**kwargs) and access.check_plugin_allowed(self.meta.name, **kwargs)

    async def check(self, *, push_kinds: set[SteamPushKind] | None = None, group_ids: set[int] | None = None):
        return await SteamService.instance().scan(
            self.context.send_text,
            self.allowed,
            send_segments=self.context.send_segments,
            get_groups=self.context.host.get_group_list,
            push_kinds=push_kinds,
            group_ids=group_ids,
        )

    def get_keywords(self) -> dict[str, str]:
        return {"关闭史低推送": "关闭本群史低推送", "开启史低推送": "恢复本群史低推送"}

    async def on_keyword(self, ctx: CommandContext) -> str | None:
        message = ctx.message
        if ctx.is_group and not ctx.args_text and any(
            seg.type == "at" and str(seg.data.get("qq")) == str(message.self_id) for seg in message.message
        ):
            return await self.group_lows(ctx, enabled=ctx.command == "开启史低推送")
        return None

    async def group_lows(self, ctx: CommandContext, *, enabled: bool) -> str:
        if not ctx.is_group or ctx.group_id is None:
            return "请在要设置的 QQ 群内使用。"
        if getattr(ctx.message.sender, "role", "") not in ("owner", "admin"):
            return "请由本群群主或管理员设置史低推送。"
        await SteamService.instance().set_group_lows(ctx.group_id, enabled)
        return f"已{'开启' if enabled else '关闭'}本群的 Steam 史低自动推送。"

    @command("关闭史低推送", help="群主或管理员关闭本群史低自动推送", usage="#关闭史低推送")
    async def disable_group_lows(self, ctx: CommandContext) -> str:
        return await self.group_lows(ctx, enabled=False)

    @command("开启史低推送", help="群主或管理员恢复本群史低自动推送", usage="#开启史低推送")
    async def enable_group_lows(self, ctx: CommandContext) -> str:
        return await self.group_lows(ctx, enabled=True)

    async def _loop(self):
        service = SteamService.instance()
        while True:
            interval = 30
            try:
                interval = (await service.config())["interval_minutes"]
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("读取 Steam 提醒设置失败：{}", type(exc).__name__)
            # 启动及热重载均等待完整周期，部署本身不触发新一轮推送。
            await asyncio.sleep(interval * 60)
            try:
                await self.check()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Steam 提醒检查失败：{}", type(exc).__name__)

    async def _candidates(self, query: str) -> list[dict]:
        rows = await SteamService.instance().search(query)
        if not rows:
            raise CustomException(msg="没有找到游戏，请尝试英文名、AppID 或 Steam 商店链接")
        exact = [r for r in rows if r["name"].casefold() == query.strip().casefold()]
        if len(exact) == 1:
            return exact
        return rows

    async def _resolve(self, query: str) -> int:
        rows = await self._candidates(query)
        if len(rows) == 1:
            return rows[0]["appid"]
        choices = "\n".join(f"{r['appid']}  {r['name']}" for r in rows)
        raise CustomException(msg=f"找到多个游戏，请补充完整游戏名或版本后关注（也可使用 AppID）：\n{choices}")

    @command("查价", help="查 Steam 国区现价与本店史低", usage="#查价 游戏名/AppID/商店链接")
    async def price(self, ctx: CommandContext) -> str:
        return await self.steam_price(ctx.args_text)

    @ai_tool(description="查询 Steam 国区本店当前价格、折扣与历史低价。query 可直接传用户说的游戏名，也支持 Steam AppID 或商店链接；多结果会直接返回前 3 款游戏的价格及名称，无需让用户改用 AppID。")
    async def steam_price(self, query: str) -> str:
        try:
            service = SteamService.instance()
            rows = await self._candidates(query)
            results = await asyncio.gather(*(service.quote(row["appid"]) for row in rows[:3]), return_exceptions=True)
            lines = [f"找到多个匹配，以下为前 {len(results)} 款游戏的价格；可用完整游戏名进一步查询。"] if len(rows) > 1 else []
            for row, result in zip(rows[:3], results, strict=True):
                if isinstance(result, CustomException):
                    lines.append(f"{row['name']}（{row['appid']}）：{result}")
                elif isinstance(result, BaseException):
                    raise result
                else:
                    lines.append(service.quote_text(result))
            return "\n\n".join(lines)
        except CustomException as exc:
            return str(exc)

    async def _follow(self, ctx, game: str, target: float | None = None, mode: str = "new") -> str:
        try:
            appid = await self._resolve(game)
            row = await SteamService.instance().create_watch(
                SteamWatchCreate(
                    appid=appid,
                    owner_id=ctx.user_id,
                    group_id=ctx.group_id if ctx.is_group else None,
                    target_price=target,
                    notify_new_low=mode in ("new", "both"),
                    notify_equal_low=mode in ("equal", "both"),
                )
            )
            rules = []
            if row["notify_new_low"]:
                rules.append("新史低")
            if row["notify_equal_low"]:
                rules.append("平史低")
            if row["target_price"] is not None:
                rules.append(f"不高于{money(round(row['target_price'] * 100))}")
            return f"已关注 {row['name']}，编号 {row['id']}\n提醒条件：{'、'.join(rules) or '仅加入愿望单'}\n通知到{'本群' if ctx.is_group else '当前私聊'}；首次只建立价格基线，不立即推送。\n取消：#取消关注 {row['id']}"
        except (CustomException, ValueError) as exc:
            return str(exc)

    @command("关注游戏", help="加入 Steam 愿望单并关注新史低", usage="#关注游戏 游戏名/AppID [新史低|平史低|全部|仅关注]")
    async def follow(self, ctx: CommandContext) -> str:
        game, mode = ctx.args_text.strip(), "new"
        modes = {"新史低": "new", "平史低": "equal", "全部": "both", "仅关注": "none"}
        parts = game.rsplit(maxsplit=1)
        if len(parts) == 2 and parts[1] in modes:
            game, mode = parts[0], modes[parts[1]]
        return await self._follow(ctx, game, mode=mode)

    @command("降价提醒", help="Steam 游戏降到指定人民币价格时提醒", usage="#降价提醒 游戏名/AppID 目标价格")
    async def target(self, ctx: CommandContext) -> str:
        parts = ctx.args_text.strip().rsplit(maxsplit=1)
        if len(parts) != 2:
            return "用法：#降价提醒 游戏名/AppID 目标价格，例如 #降价提醒 1245620 150"
        try:
            value = float(parts[1].lstrip("¥￥"))
            SteamWatchCreate(appid=1, owner_id=ctx.user_id, target_price=value)
        except ValueError:
            return "目标价格须为 0–100000 之间的人民币金额"
        return await self._follow(ctx, parts[0], target=value, mode="none")

    @ai_tool(
        description="用户明确要求时为其创建或更新 Steam 关注。game 是游戏名/AppID；mode 为 new(新史低)、equal(平史低)、both(二者)、none(仅关注/仅目标价)，target_price 可设人民币目标价格。绑定当前用户与会话，同一游戏更新原关注规则。"
    )
    async def steam_follow(self, game: str, mode: str = "new", target_price: float | None = None) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "需要当前 QQ 会话才能创建关注"
        if mode not in ("new", "equal", "both", "none"):
            return "mode 必须是 new / equal / both / none"
        return await self._follow(ctx, game, target_price, mode)

    async def _wishlist(self, ctx) -> str:
        rows = [r for r in await SteamService.instance().watches() if r["owner_id"] == ctx.user_id and r["group_id"] == (ctx.group_id if ctx.is_group else None)]
        if not rows:
            return "当前会话没有你的 Steam 关注。使用 #关注游戏 游戏名、#订阅喜加一 或 #订阅Epic喜加一。"
        lines = ["你的 Steam 关注（当前会话）："]
        for row in rows:
            rules = []
            if row["kind"] == "price":
                if row["notify_new_low"]:
                    rules.append("新史低")
                if row["notify_equal_low"]:
                    rules.append("平史低")
                if row["target_price"] is not None:
                    rules.append(f"≤{row['target_price']:.2f}元")
            lines.append(f"{row['id']} · {row['name']} · {'启用' if row['enabled'] else '暂停'} · {'/'.join(rules) or '关注'}")
        return "\n".join(lines) + "\n取消：#取消关注 编号；同一游戏再次关注可更新提醒条件。"

    @command("我的愿望单", help="查看自己在当前会话的 Steam 关注", usage="#我的愿望单")
    async def wishlist(self, ctx: CommandContext) -> str:
        return await self._wishlist(ctx)

    @ai_tool(description="查看当前用户在当前 QQ 会话创建的 Steam 游戏关注、目标价格与喜加一订阅。")
    async def steam_wishlist(self) -> str:
        ctx = get_ai_tool_context()
        return await self._wishlist(ctx) if ctx else "需要当前 QQ 会话"

    async def _cancel(self, ctx, watch_id: str) -> str:
        try:
            await SteamService.instance().change_watch(watch_id.strip(), owner_id=ctx.user_id)
            return "已取消关注"
        except CustomException as exc:
            return str(exc)

    @command("取消关注", help="取消自己的 Steam 关注或喜加一订阅", usage="#取消关注 编号")
    async def cancel(self, ctx: CommandContext) -> str:
        return await self._cancel(ctx, ctx.args_text)

    @ai_tool(description="用户明确要求时取消其 Steam 关注。watch_id 必须来自用户的关注列表，不可猜测。")
    async def steam_unfollow(self, watch_id: str) -> str:
        ctx = get_ai_tool_context()
        return await self._cancel(ctx, watch_id) if ctx else "需要当前 QQ 会话"

    @command("喜加一", help="查看当前 Steam 免费游戏领取活动", usage="#喜加一")
    async def free_games(self, ctx: CommandContext) -> str:
        try:
            service = SteamService.instance()
            rows = await service.giveaways()
            return service.giveaway_text(await service.localized_giveaways(rows[:5])) if rows else "目前 Steam 国区商店没有查到可直接免费入库的限时活动。"
        except CustomException as exc:
            return str(exc)

    @command("订阅喜加一", help="有新的 Steam 免费游戏活动时提醒", usage="#订阅喜加一")
    async def follow_free(self, ctx: CommandContext) -> str:
        try:
            row = await SteamService.instance().create_watch(SteamWatchCreate(kind="giveaway", owner_id=ctx.user_id, group_id=ctx.group_id if ctx.is_group else None))
            return f"已订阅 Steam 喜加一，编号 {row['id']}。仅提醒后续新活动；当前活动用 #喜加一 查询。\n取消：#取消关注 {row['id']}"
        except CustomException as exc:
            return str(exc)

    @ai_tool(description="查询当前 Steam 免费游戏领取活动。subscribe 默认为 false；仅当用户明确要求订阅新活动时设为 true，绑定当前用户与当前会话，之后仅推送新活动。")
    async def steam_giveaways(self, subscribe: bool = False) -> str:
        ctx = get_ai_tool_context()
        if subscribe:
            return await self.follow_free(ctx) if ctx else "需要当前 QQ 会话才能订阅"
        return await self.free_games(ctx)

    @command("Epic喜加一", help="查看当前 Epic 免费游戏领取活动", usage="#Epic喜加一")
    async def epic_free_games(self, ctx: CommandContext) -> str:
        try:
            service = SteamService.instance()
            rows = await service.epic_giveaways()
            return service.giveaway_text(rows[:5], platform="Epic") if rows else "目前数据源没有可用的 Epic 免费游戏活动。"
        except CustomException as exc:
            return str(exc)

    @command("订阅Epic喜加一", help="有新的 Epic 免费游戏活动时提醒", usage="#订阅Epic喜加一")
    async def follow_epic_free(self, ctx: CommandContext) -> str:
        try:
            row = await SteamService.instance().create_watch(
                SteamWatchCreate(kind="epic_giveaway", owner_id=ctx.user_id, group_id=ctx.group_id if ctx.is_group else None)
            )
            return f"已订阅 Epic 喜加一，编号 {row['id']}。仅提醒后续新活动；当前活动用 #Epic喜加一 查询。\n取消：#取消关注 {row['id']}"
        except CustomException as exc:
            return str(exc)

    @ai_tool(description="查询当前 Epic Games Store 免费游戏领取活动。仅在用户明确要求订阅 Epic 新活动时将 subscribe 设为 true，绑定当前 QQ 会话。")
    async def epic_giveaways(self, subscribe: bool = False) -> str:
        ctx = get_ai_tool_context()
        if subscribe:
            return await self.follow_epic_free(ctx) if ctx else "需要当前 QQ 会话才能订阅"
        return await self.epic_free_games(ctx)
