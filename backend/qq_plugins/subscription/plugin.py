"""定时订阅插件：根据用户说的时间，定时调用其他插件并把结果发送给用户。

QQ 端交互（命令模式）：
- ``#订阅 每天08:00 天气 北京``  创建订阅（到点执行 ``#天气 北京`` 并把结果发给订阅者）
- ``#订阅列表``                 查看自己的订阅
- ``#订阅取消 3``               取消订阅
- ``#订阅开关 3``               启用/停用订阅

AI 模式（@机器人 对话，LangChain 工具，需插件「作为工具」开关开启）：
- 「每天早上8点给我发北京天气」     → 调用 create_scheduled_task 创建
- 「我有哪些定时任务？取消第2个」   → 调用 list/cancel_scheduled_task

时间格式（第一个参数）：
- ``每天08:00`` / ``每天8点`` / ``每天8点30分``
- ``每周一09:30`` / ``每周日10点``
- ``每小时``
- 标准 cron（分 时 日 月 周），如 ``0 9 * * 1-5``

调度实现：插件加载后启动 asyncio 后台循环，每 30 秒扫描启用中的订阅，
用 croniter 判断是否命中当前分钟；执行记录（时间/结果/次数）写回数据库，
网页端（/qqbot/subscription/*）可查看与开关。

群报表自动订阅：插件加载后自动为机器人加入的所有群创建「日报(每天) / 周报(每周)」订阅，
无需手工逐群配置；创建幂等去重、受群日报插件黑白名单过滤、每 6 小时复扫一次覆盖新群；
时间与开关见下方 ``AUTO_REPORT_SUBSCRIPTIONS`` / ``AUTO_PROVISION_ENABLED`` 常量。
"""

import asyncio
import re
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Any

from croniter import croniter

from app.core.logger import logger
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.subscription.schema import QqBotSubscriptionCreateSchema
from app.modules.qqbot.subscription.service import SubscriptionService

# 每用户订阅数量上限（防滥用）
MAX_SUBSCRIPTIONS = 10
# 扫描间隔（秒）
SCAN_INTERVAL = 30
# 群成员可共同管理的命令：发往「本群」的这些订阅，任意群员都可启停/取消
GROUP_MANAGED_COMMANDS = ("日报", "周报")

# ── 群报表自动订阅（为机器人加入的所有群自动创建「日报 / 周报」订阅） ──
# 总开关：False 则不再自动创建（已创建的订阅不受影响，可在网页端管理）
AUTO_PROVISION_ENABLED = True
# 自动创建的报表订阅（时间可改；到点执行并把报表发到群）
AUTO_REPORT_SUBSCRIPTIONS: tuple[dict[str, str], ...] = (
    {"schedule": "每天23:30", "command": "日报"},
    {"schedule": "每周日22:00", "command": "周报"},
)
# 复扫间隔（秒）：覆盖后加入的新群（创建幂等，不会重复）
AUTO_PROVISION_RESCAN_INTERVAL = 6 * 3600

_WEEKDAY_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}
_CRON_TOKEN_RE = re.compile(r"^[\d,\-*/]+$")

HELP_TEXT = (
    "用法：#订阅 <时间> <命令> [参数]\n"
    "示例：#订阅 每天08:00 天气 北京\n"
    "时间格式：每天08:00 ｜ 每周一09:30 ｜ 每小时 ｜ cron表达式(如 0 9 * * 1-5)"
)


def parse_schedule(text: str) -> tuple[str, str] | None:
    """解析时间表达 → (cron 表达式, 可读描述)；无法识别返回 None。"""
    t = (text or "").strip()
    if not t:
        return None

    if t in ("每小时", "每小时整点"):
        return "0 * * * *", "每小时整点"

    match = re.fullmatch(r"每天\s*(\d{1,2})\s*(?:[:：点]\s*(\d{1,2})?\s*分?)?", t)
    if match:
        hour = int(match.group(1))
        minute = int(match.group(2)) if match.group(2) else 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{minute} {hour} * * *", f"每天 {hour:02d}:{minute:02d}"

    match = re.fullmatch(r"每周([一二三四五六日天])\s*(\d{1,2})\s*(?:[:：点]\s*(\d{1,2})?\s*分?)?", t)
    if match:
        day = _WEEKDAY_MAP[match.group(1)]
        hour = int(match.group(2))
        minute = int(match.group(3)) if match.group(3) else 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"{minute} {hour} * * {day}", f"每周{match.group(1)} {hour:02d}:{minute:02d}"

    parts = t.split()
    if len(parts) == 5 and all(_CRON_TOKEN_RE.fullmatch(p) for p in parts):
        return t, f"cron: {t}"

    return None


class SubscriptionPlugin(QQPlugin):
    """定时订阅插件"""

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._scan_task: asyncio.Task | None = None
        self._provision_task: asyncio.Task | None = None

    # ── 生命周期：启停调度循环 ──

    async def on_load(self) -> None:
        self._scan_task = asyncio.create_task(self._scan_loop())
        self._provision_task = asyncio.create_task(self._provision_loop())
        logger.info("订阅调度已启动（每 {} 秒扫描一次）", SCAN_INTERVAL)

    async def on_unload(self) -> None:
        for task in (self._scan_task, self._provision_task):
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
        self._scan_task = None
        self._provision_task = None
        logger.info("订阅调度已停止")

    # ── 调度循环 ──

    async def _scan_loop(self) -> None:
        """后台调度循环：扫描启用中的订阅，命中 cron 的执行"""
        await asyncio.sleep(10)  # 等服务与数据库就绪
        while True:
            try:
                await self._scan_once()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.exception("订阅扫描失败: {}", e)
            await asyncio.sleep(SCAN_INTERVAL)

    async def _scan_once(self) -> None:
        service = SubscriptionService.instance()
        now_floor = datetime.now().replace(second=0, microsecond=0)
        for subscription in await service.list_enabled_subscriptions():
            if not self._is_due(subscription.cron, now_floor, subscription.last_run_time):
                continue
            with suppress(Exception):
                await service.execute_subscription(subscription.id)

    @staticmethod
    def _is_due(cron: str, now_floor: datetime, last_run: datetime | None) -> bool:
        """是否命中当前分钟（本分钟已执行过则跳过，保证 30 秒扫描不重复触发）"""
        if last_run is not None:
            if last_run.tzinfo is not None:  # 兼容带时区的历史数据
                last_run = last_run.replace(tzinfo=None)
            if last_run >= now_floor:
                return False
        try:
            previous_minute = now_floor - timedelta(minutes=1)
            return croniter(cron, previous_minute).get_next(datetime) == now_floor
        except Exception:
            return False

    # ── 群报表自动订阅 ──

    async def _provision_loop(self) -> None:
        """后台循环：为所有群自动创建报表订阅（幂等；周期复扫覆盖后加入的新群）"""
        await asyncio.sleep(20)  # 等消息链路与数据库就绪
        while True:
            try:
                await self._provision_report_subscriptions()
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning("群报表自动订阅失败: {}", e)
            await asyncio.sleep(AUTO_PROVISION_RESCAN_INTERVAL)

    async def _provision_report_subscriptions(self) -> None:
        """为机器人加入的所有群补齐缺省的报表订阅。

        - 幂等：已存在「同命令 + 同群」的订阅（无论谁创建 / 是否停用）即跳过；
        - 名单过滤：群日报插件未开放的群（白名单外 / 黑名单内）不创建；
        - 归属：默认挂在主人账号下（未配置主人则归系统），网页端与 #订阅列表 均可管理。
        """
        if not AUTO_PROVISION_ENABLED:
            return
        core = QqBotService.instance()
        groups: list[dict[str, Any]] = []
        for _ in range(5):  # 消息链路可能尚未就绪：最多等约 50 秒
            groups = await core.get_group_list()
            if groups:
                break
            await asyncio.sleep(10)
        if not groups:
            logger.debug("群报表自动订阅：暂未取到群列表，跳过本轮")
            return

        config = await core.get_ai_runtime_config() or {}
        owner_user_id = int(config.get("owner_qq") or 0)

        service = SubscriptionService.instance()
        existing = {(s.command, s.target_type, s.target_id) for s in await service.list_all_subscriptions()}
        access = AccessService.instance()
        created = 0
        for group in groups:
            group_id = int(group.get("group_id") or 0)
            if group_id <= 0 or not access.check_plugin_allowed("group_report", group_id=group_id, user_id=0):
                continue
            for item in AUTO_REPORT_SUBSCRIPTIONS:
                parsed = parse_schedule(item["schedule"])
                if parsed is None or (item["command"], "group", group_id) in existing:
                    continue
                cron, readable = parsed
                await service.create_subscription(
                    QqBotSubscriptionCreateSchema(
                        name=f"群报表 · {item['command']}"[:64],
                        owner_user_id=owner_user_id,
                        target_type="group",
                        target_id=group_id,
                        command=item["command"],
                        args="",
                        cron=cron,
                        schedule_text=readable,
                        enabled=True,
                    ),
                )
                existing.add((item["command"], "group", group_id))
                created += 1
        if created:
            logger.info("群报表自动订阅：新建 {} 条（扫描 {} 个群）", created, len(groups))

    async def _is_owner(self, user_id: int) -> bool:
        """当前用户是否为机器人主人（``owner_qq`` 已配置且等于 ``user_id``）。

        主人可管理**全部**订阅（含系统自动创建的日报/周报，其归属为 0）；普通用户只能管理自己的。
        """
        config = await QqBotService.instance().get_ai_runtime_config()
        owner_qq = int((config or {}).get("owner_qq") or 0)
        return owner_qq > 0 and user_id == owner_qq

    @staticmethod
    def _can_manage(subscription: Any, user_id: int, *, is_group: bool, group_id: int) -> bool:
        """普通用户能否管理某订阅：自己的订阅，或（群聊下）发往本群的日报/周报。"""
        if subscription.owner_user_id == user_id:
            return True
        if (
            is_group
            and subscription.target_type == "group"
            and subscription.target_id == group_id
            and subscription.command in GROUP_MANAGED_COMMANDS
        ):
            return True
        return False

    async def _list_manageable(self, ctx: Any) -> list[Any]:
        """列出当前用户可管理的订阅（群聊含发往本群的日报/周报，私聊仅自己）。"""
        service = SubscriptionService.instance()
        own = list(await service.list_user_subscriptions(ctx.user_id))
        if ctx.is_group:
            group_id = int(ctx.group_id or 0)
            if group_id > 0:
                seen = {s.id for s in own}
                result = list(own)
                for sub in await service.list_group_report_subscriptions(group_id):
                    if sub.id not in seen:
                        result.append(sub)
                return result
        return own

    # ── 命令：创建订阅 ──

    @command("订阅", help="创建定时订阅", usage="#订阅 每天08:00 天气 北京")
    async def cmd_subscribe(self, ctx: CommandContext) -> str:
        args = ctx.args
        if len(args) < 2:
            return HELP_TEXT

        parsed = parse_schedule(args[0])
        if parsed is None:
            return f"无法识别时间格式：{args[0]}\n{HELP_TEXT}"
        cron, readable = parsed

        command_name = args[1]
        command_args = " ".join(args[2:])
        if QqBotService.instance().plugins.find_command(command_name) is None:
            return f"命令 #{command_name} 不存在或所属插件未启用"

        service = SubscriptionService.instance()
        if await service.count_user_subscriptions(ctx.user_id) >= MAX_SUBSCRIPTIONS:
            return f"订阅数量已达上限（{MAX_SUBSCRIPTIONS} 条），请先用 #订阅取消 清理"

        target_type = "group" if ctx.is_group else "private"
        target_id = int(ctx.group_id if ctx.is_group else ctx.user_id)
        command_line = f"#{command_name} {command_args}".strip()
        subscription = await service.create_subscription(
            QqBotSubscriptionCreateSchema(
                name=command_line[:64],
                owner_user_id=ctx.user_id,
                target_type=target_type,
                target_id=target_id,
                command=command_name,
                args=command_args[:255],
                cron=cron,
                schedule_text=readable,
                enabled=True,
            ),
        )
        where = "本群" if ctx.is_group else "私聊"
        return (
            f"✅ 订阅已创建（编号 {subscription.id}）\n"
            f"时间：{readable}\n"
            f"执行：{command_line}\n"
            f"发送到：{where}\n"
            f"管理：#订阅列表 ｜ 取消：#订阅取消 {subscription.id}"
        )

    # ── 命令：我的订阅列表 ──

    @command("订阅列表", help="查看我的定时订阅")
    async def cmd_list(self, ctx: CommandContext) -> str:
        service = SubscriptionService.instance()
        if await self._is_owner(ctx.user_id):
            subscriptions = await service.list_all_subscriptions()
            if not subscriptions:
                return f"还没有任何订阅。\n{HELP_TEXT}"
            lines = [f"全部订阅（{len(subscriptions)} 条，含系统自动）："]
            for sub in subscriptions:
                state = "✅启用" if sub.enabled else "⏸停用"
                where = "本群" if sub.target_type == "group" else "私聊"
                mark = "〔系统〕" if sub.owner_user_id == 0 else ""
                lines.append(f"[{sub.id}] {sub.schedule_text or sub.cron} · #{sub.command} {sub.args} · {state} · 发至{where}{mark}")
            lines.append("操作：#订阅取消 <编号> ｜ #订阅开关 <编号>")
            return "\n".join(lines)
        subscriptions = await self._list_manageable(ctx)
        if not subscriptions:
            return f"你还没有可管理的订阅。\n{HELP_TEXT}"
        lines = [f"可管理的订阅（{len(subscriptions)} 条）："]
        for sub in subscriptions:
            state = "✅启用" if sub.enabled else "⏸停用"
            where = "本群" if sub.target_type == "group" else "私聊"
            mark = "〔本群〕" if sub.owner_user_id == 0 else ""
            lines.append(f"[{sub.id}] {sub.schedule_text or sub.cron} · #{sub.command} {sub.args} · {state} · 发至{where}{mark}")
        lines.append("操作：#订阅取消 <编号> ｜ #订阅开关 <编号>")
        return "\n".join(lines)

    # ── 命令：取消订阅 ──

    @command("订阅取消", help="取消定时订阅", usage="#订阅取消 1")
    async def cmd_cancel(self, ctx: CommandContext) -> str:
        if not ctx.args:
            return "用法：#订阅取消 <编号>（编号见 #订阅列表）"
        try:
            subscription_id = int(ctx.args[0])
        except ValueError:
            return "编号必须是数字，如 #订阅取消 1"
        service = SubscriptionService.instance()
        if await self._is_owner(ctx.user_id):
            ok = await service.delete_subscription_any(subscription_id)
            return f"✅ 订阅 [{subscription_id}] 已删除" if ok else f"未找到订阅 [{subscription_id}]"
        sub = await service.get_subscription(subscription_id)
        if sub is None:
            return f"未找到订阅 [{subscription_id}]"
        if not self._can_manage(sub, ctx.user_id, is_group=ctx.is_group, group_id=int(ctx.group_id or 0)):
            return f"无权操作订阅 [{subscription_id}]"
        await service.delete_subscription_any(subscription_id)
        return f"✅ 订阅 [{subscription_id}] 已删除"

    # ── 命令：启用/停用订阅 ──

    @command("订阅开关", help="启用/停用定时订阅", usage="#订阅开关 1")
    async def cmd_toggle(self, ctx: CommandContext) -> str:
        if not ctx.args:
            return "用法：#订阅开关 <编号>（切换启用/停用）"
        try:
            subscription_id = int(ctx.args[0])
        except ValueError:
            return "编号必须是数字，如 #订阅开关 1"
        service = SubscriptionService.instance()
        if await self._is_owner(ctx.user_id):
            state = await service.toggle_subscription_any(subscription_id)
            if state is None:
                return f"未找到订阅 [{subscription_id}]"
            return f"订阅 [{subscription_id}] 已{'启用 ✅' if state else '停用 ⏸'}"
        sub = await service.get_subscription(subscription_id)
        if sub is None:
            return f"未找到订阅 [{subscription_id}]"
        if not self._can_manage(sub, ctx.user_id, is_group=ctx.is_group, group_id=int(ctx.group_id or 0)):
            return f"无权操作订阅 [{subscription_id}]"
        state = await service.toggle_subscription_any(subscription_id)
        return f"订阅 [{subscription_id}] 已{'启用 ✅' if state else '停用 ⏸'}"

    # ── AI 工具：让 AI（LangChain）也能创建/管理订阅 ──────────────────
    #
    # 说明：AI 工具方法不带 ctx 参数，通过 get_ai_tool_context() 获取
    # 当前会话（谁在群里/私聊里问的），据此确定订阅归属与消息发送目标。

    @ai_tool(
        name="create_scheduled_task",
        description=(
            "为用户创建「定时任务」：到点后自动执行指定命令，并把执行结果发送给用户。"
            "参数 schedule：时间表达，必须使用以下格式之一：'每天08:00'、'每周一09:30'、'每小时'（整点）、"
            "或标准 cron（如 '0 9 * * 1-5'）——请先把用户口语化的时间（如'每天早上八点'）换算成这些格式再调用；"
            "参数 command：要执行的命令名（不含 # 号，必须是已注册的命令，如 '天气'）；"
            "参数 command_args：命令参数（如 '北京'，没有则不填）。"
        ),
    )
    async def tool_create_subscription(self, schedule: str, command: str, command_args: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"

        parsed = parse_schedule(schedule)
        if parsed is None:
            return f"无法识别时间格式「{schedule}」。可用：每天08:00 ｜ 每周一09:30 ｜ 每小时 ｜ cron(如 0 9 * * 1-5)，请转换后重试"
        cron, readable = parsed

        command_name = (command or "").strip().lstrip("#").strip()
        args_text = (command_args or "").strip()
        core = QqBotService.instance()
        if core.plugins.find_command(command_name) is None:
            names = sorted({name for plugin in core.plugins.list_plugins() if plugin.enabled for name in plugin.commands})
            return f"命令 #{command_name} 不存在或所属插件未启用。当前可用命令：{'、'.join(names) or '（暂无）'}"

        service = SubscriptionService.instance()
        if await service.count_user_subscriptions(ctx.user_id) >= MAX_SUBSCRIPTIONS:
            return f"订阅数量已达上限（{MAX_SUBSCRIPTIONS} 条），请先取消部分订阅（可用 list_my_scheduled_tasks 查询）"

        target_type = "group" if ctx.is_group else "private"
        target_id = int(ctx.group_id if ctx.is_group else ctx.user_id)
        command_line = f"#{command_name} {args_text}".strip()
        subscription = await service.create_subscription(
            QqBotSubscriptionCreateSchema(
                name=command_line[:64],
                owner_user_id=ctx.user_id,
                target_type=target_type,
                target_id=target_id,
                command=command_name,
                args=args_text[:255],
                cron=cron,
                schedule_text=readable,
                enabled=True,
            ),
        )
        where = "本群" if ctx.is_group else "私聊"
        return f"✅ 定时任务已创建（编号 {subscription.id}）：{readable} 执行「{command_line}」，结果将发送到{where}。"

    @ai_tool(
        name="list_my_scheduled_tasks",
        description=(
            "查询定时任务列表：编号、时间、执行命令与启用状态。取消或启停任务前先用本工具获取编号。"
            "普通用户看到的是自己创建的任务，以及本群自动的日报/周报推送；机器人主人（owner）看到的是全部任务。"
        ),
    )
    async def tool_list_subscriptions(self) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        service = SubscriptionService.instance()
        if await self._is_owner(ctx.user_id):
            subscriptions = await service.list_all_subscriptions()
            if not subscriptions:
                return "当前还没有任何定时任务"
            lines = [f"共 {len(subscriptions)} 个定时任务（含系统自动）："]
            for sub in subscriptions:
                state = "启用" if sub.enabled else "停用"
                where = "本群" if sub.target_type == "group" else "私聊"
                mark = "（系统）" if sub.owner_user_id == 0 else ""
                lines.append(f"[{sub.id}] {sub.schedule_text or sub.cron} · #{sub.command} {sub.args} · {state} · 发至{where}{mark}")
            return "\n".join(lines)
        subscriptions = await self._list_manageable(ctx)
        if not subscriptions:
            return "当前用户还没有任何可管理的定时任务"
        lines = [f"共 {len(subscriptions)} 个定时任务："]
        for sub in subscriptions:
            state = "启用" if sub.enabled else "停用"
            where = "本群" if sub.target_type == "group" else "私聊"
            mark = "（系统）" if sub.owner_user_id == 0 else ""
            lines.append(f"[{sub.id}] {sub.schedule_text or sub.cron} · #{sub.command} {sub.args} · {state} · 发至{where}{mark}")
        return "\n".join(lines)

    @ai_tool(
        name="cancel_scheduled_task",
        description=(
            "取消（删除）某个定时任务。参数 subscription_id：任务编号（可先用 list_my_scheduled_tasks 查询）。"
            "普通用户可取消自己的任务和本群的日报/周报推送；机器人主人可取消任意任务。"
        ),
    )
    async def tool_cancel_subscription(self, subscription_id: int) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        service = SubscriptionService.instance()
        if await self._is_owner(ctx.user_id):
            ok = await service.delete_subscription_any(int(subscription_id))
            return f"✅ 定时任务 [{subscription_id}] 已取消" if ok else f"未找到定时任务 [{subscription_id}]"
        sub = await service.get_subscription(int(subscription_id))
        if sub is None:
            return f"未找到定时任务 [{subscription_id}]"
        if not self._can_manage(sub, ctx.user_id, is_group=ctx.is_group, group_id=int(ctx.group_id or 0)):
            return f"无权操作定时任务 [{subscription_id}]"
        await service.delete_subscription_any(int(subscription_id))
        return f"✅ 定时任务 [{subscription_id}] 已取消"

    @ai_tool(
        name="toggle_scheduled_task",
        description=(
            "启用或停用某个定时任务。参数 subscription_id：任务编号；参数 enabled：true=启用，false=停用。"
            "普通用户可启停自己的任务和本群的日报/周报推送；机器人主人可启停任意任务。"
        ),
    )
    async def tool_toggle_subscription(self, subscription_id: int, enabled: bool) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中调用"
        service = SubscriptionService.instance()
        if await self._is_owner(ctx.user_id):
            ok = await service.set_subscription_state_any(int(subscription_id), bool(enabled))
        else:
            sub = await service.get_subscription(int(subscription_id))
            if sub is None:
                return f"未找到定时任务 [{subscription_id}]"
            if not self._can_manage(sub, ctx.user_id, is_group=ctx.is_group, group_id=int(ctx.group_id or 0)):
                return f"无权操作定时任务 [{subscription_id}]"
            ok = await service.set_subscription_state_any(int(subscription_id), bool(enabled))
        action = "启用 ✅" if enabled else "停用 ⏸"
        return f"定时任务 [{subscription_id}] 已{action}" if ok else f"未找到定时任务 [{subscription_id}]"
