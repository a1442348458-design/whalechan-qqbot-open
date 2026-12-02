"""鹿历：图片结果与文字提醒，随机均由代码执行。"""

import asyncio
import base64
import random
import re
from datetime import date, timedelta

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.deer_calendar import service as game
from app.modules.qqbot.deer_calendar.migration import initialize

from .avatars import avatar
from .cards import render_duel, render_help, render_leaderboard, render_lift, render_notice, render_profile
from .copy import DEER_REPEATS, GUARD_QUESTIONS, GUARD_TAUNTS
from .render import render_calendar

USAGE = ("鹿 / 戒鹿 [昨天/前天/大前天/N天前/YYYY-MM-DD…]：记录今天或补最近7天，"
         "多天用空格或 ~ 分隔（如 鹿 10-24~10-26）。\n"
         "鹿一天最多记3次，戒鹿每天一次；每月最多补7天。\n"
         "鹿历 [YYYY-MM] / 鹿鹿档案 / 拼刀 [@群友] / 鹿鹿榜 [页码] / 举铁 / 拼刀帮助")
RELATIVE_DAYS = {"今天": 0, "昨天": 1, "前天": 2, "大前天": 3}
GAME_ACTIONS = {"鹿鹿档案", "拼刀", "鹿鹿榜", "拼刀帮助", "举铁"}


class DeerCalendarPlugin(QQPlugin):
    async def on_load(self) -> None:
        await initialize()

    def get_keywords(self) -> dict[str, str]:
        return {"鹿": "小鹿打卡", "戒鹿": "戒鹿打卡", "标记戒鹿": "戒鹿打卡", "鹿历": "查看月历",
                "鹿鹿档案": "查看档案", "拼刀": "和群友拼刀", "鹿鹿榜": "查看排名", "拼刀帮助": "图片玩法指南", "举铁": "举铁增加长度"}

    async def on_keyword(self, ctx: CommandContext) -> None:
        action = "戒鹿" if ctx.command == "标记戒鹿" else ctx.command
        await self._handle(ctx, action, " ".join(ctx.args))

    @command("鹿鹿档案", help="查看长度、胜负和恢复状态", usage="#鹿鹿档案")
    async def cmd_profile(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "鹿鹿档案")

    @command("拼刀", help="与群友对决，不指定对手则优先在本群随机匹配", usage="#拼刀 [@群友]")
    async def cmd_duel(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "拼刀")

    @command("鹿鹿榜", help="查看全库排名，默认显示你所在的那一页", usage="#鹿鹿榜 [页码]")
    async def cmd_leaderboard(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "鹿鹿榜", " ".join(ctx.args))

    @command("举铁", help="随机增加长度，冷却5～30分钟", usage="#举铁")
    async def cmd_lift(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "举铁")

    @command("拼刀帮助", help="查看图片玩法指南", usage="#拼刀帮助")
    async def cmd_game_help(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "拼刀帮助")

    @command("鹿", help="小鹿打卡，可补最近7天，支持一次补多天", usage="#鹿 [日期…]")
    async def cmd_deer(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "鹿", " ".join(ctx.args))

    @command("戒鹿", help="直接记录戒鹿打卡，可补最近7天并一次补多天", usage="#戒鹿 [日期…]")
    async def cmd_guard(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "戒鹿", " ".join(ctx.args))

    @command("鹿历", help="查看自己的月历图片", usage="#鹿历 [YYYY-MM]")
    async def cmd_calendar(self, ctx: CommandContext) -> None:
        await self._handle(ctx, "鹿历", " ".join(ctx.args))

    @ai_tool(name="deer_calendar", description="用户明确要记录鹿或没鹿时调用，action为鹿、戒鹿（没鹿）或鹿历。"
             "打卡day支持今天、昨天、前天、大前天、N天前或YYYY-MM-DD，空为今天；用户说相对日期时必须原样传入，"
             "不要自行换算具体日期，代码按上海当前日期计算。用户要一次补多天时，把多个日期用空格或 ~ 原样拼进day，"
             "如「昨天 前天」「3天前 2天前」「2026-10-10~2026-10-12」，代码会一次写入并只发送一份最终结果。"
             "只能补最近7天且每月最多补7天，鹿一天最多3次，戒鹿每天一次。"
             "查询用鹿历，month为YYYY-MM。戒鹿直接落库并发送固定文案提醒，不需要用户确认；重复戒鹿只回一句吐槽。"
             "图片和提醒都由代码生成，发图后不要重复解释或生成文案。")
    async def deer_calendar(self, action: str = "鹿历", month: str = "", day: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "只能在QQ会话中使用。"
        if action not in ("鹿", "戒鹿", "鹿历") or (action == "鹿历" and day) or (action != "鹿历" and month):
            await self._notice(ctx, "用法提示", USAGE)
        else:
            await self._handle(ctx, action, month if action == "鹿历" else day)
        return "结果图片已发送，无需重复回复。"

    @ai_tool(name="deer_length_game", description="鹿历小游戏。action为鹿鹿档案、拼刀、鹿鹿榜、举铁或拼刀帮助。"
             "举铁增加0.10～1.00cm并随机冷却5～30分钟；拼刀冷却30分钟。鹿鹿榜默认显示用户自己所在的名次段，"
             "page为页码，每页10人。拼刀须用户明确要求，target_qq为对方QQ；不传target_qq则先在本群随机匹配，"
             "本群没有其他玩家时才从全库随机匹配一个空闲对手。"
             "代码生成全部随机胜负、增减、恢复时间和图片，"
             "AI不能传入结算数值。收到已发送后不要再编写战报或文案。")
    async def deer_length_game(self, action: str = "鹿鹿档案", target_qq: int = 0, page: int = 0) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "只能在QQ会话中使用。"
        if action not in GAME_ACTIONS:
            await self._notice(ctx, "用法提示", USAGE)
        else:
            await self._handle(ctx, action, str(page) if page else "", target_qq=target_qq)
        return "结果图片已发送，无需重复回复。"

    async def _deliver(self, ctx, png, caption):
        await self._send_image(ctx, png)
        await self._send_text(ctx, caption)

    async def _send_image(self, ctx, png):
        await ctx.reply_segments([{"type": "image",
                                   "data": {"file": "base64://" + base64.b64encode(png).decode()}}])

    async def _send_text(self, ctx, text):
        await ctx.reply(text, quote=False)

    async def _notice(self, ctx, title, body, hint=""):
        summary = body if len(body) <= 120 else body[:117] + "…"
        await self._deliver(ctx, await asyncio.to_thread(render_notice, title, body, hint), f"{title}：{summary}")

    async def _handle(self, ctx, action, argument="", target_qq=0):
        try:
            group_id = getattr(ctx, "group_id", None) or 0
            if action == "鹿鹿档案":
                player = await game.profile(ctx.user_id, ctx.sender_nickname, group_id)
                image = await avatar(ctx.user_id, ctx.sender_nickname)
                summary = f"{player['nickname'][:18]}：{player['effective'] / 100:.2f} cm，拼刀 {player['wins']}胜{player['losses']}负。"
                if player["remaining"]:
                    summary += f" {player['remaining']}秒后恢复。"
                elif player["cooldown_remaining"]:
                    summary += f" 拼刀冷却 {player['cooldown_remaining']}秒。"
                if player["lift_remaining"]:
                    summary += f" 举铁冷却 {player['lift_remaining']}秒。"
                await self._deliver(ctx, await asyncio.to_thread(render_profile, player, image), summary)
            elif action == "举铁":
                result = await game.lift(ctx.user_id, ctx.sender_nickname, group_id)
                portrait = await avatar(ctx.user_id, ctx.sender_nickname)
                minutes, seconds = divmod(result["seconds"], 60)
                summary = (f"举铁成功：+{result['gain'] / 100:.2f} cm，当前 {result['length'] / 100:.2f} cm；"
                           f"冷却 {minutes}分{seconds:02d}秒。")
                await self._deliver(ctx, await asyncio.to_thread(render_lift, result, portrait), summary)
            elif action == "鹿鹿榜":
                page = 0
                if argument.strip():
                    if not re.fullmatch(r"[0-9]{1,3}", argument.strip()):
                        raise ValueError("页码请用数字，例如：鹿鹿榜 2（每页 10 人）")
                    page = int(argument.strip())
                board = await game.leaderboard(ctx.user_id, page)
                portraits = await asyncio.gather(*(avatar(row["user_id"], row["nickname"]) for row in board["rows"]))
                if board["total"]:
                    summary = f"鹿鹿榜第 {board['start']}-{board['end']} 名，全库共 {board['total']} 人。"
                    summary += f"你第 {board['me']['rank']} 名。" if board["me"] else "你还没上榜。"
                else:
                    summary = "鹿鹿榜暂无玩家，发送「鹿鹿档案」加入。"
                await self._deliver(ctx, await asyncio.to_thread(render_leaderboard, board, portraits), summary)
            elif action == "拼刀帮助":
                await self._deliver(ctx, await asyncio.to_thread(render_help), "玩法指南：打卡、举铁、拼刀和排行榜。")
            elif action == "拼刀":
                if not group_id:
                    raise ValueError("拼刀只能在群聊中进行。")
                target_qq = target_qq or self._target(ctx)
                if target_qq and not 0 < target_qq < 2**63:
                    raise ValueError("QQ 号不正确，请 @群友，或直接发送「拼刀」随机匹配。")
                result = await game.duel(group_id, ctx.user_id, target_qq, ctx.sender_nickname)
                portraits = await asyncio.gather(*(avatar(p["user_id"], p["nickname"]) for p in
                                                   (result["attacker"], result["defender"])))
                winner = result["attacker"] if result["attacker"]["user_id"] == result["winner_id"] else result["defender"]
                loser = result["defender"] if winner is result["attacker"] else result["attacker"]
                summary = (f"拼刀：{winner['nickname'][:14]}胜 +{result['gain'] / 100:.2f} cm；"
                           f"{loser['nickname'][:14]}负 -{result['loss'] / 100:.2f} cm。")
                await self._deliver(ctx, await asyncio.to_thread(render_duel, result, *portraits), summary)
            elif action in ("鹿", "戒鹿", "鹿历"):
                await self._calendar(ctx, action, argument, group_id)
            else:
                await self._notice(ctx, "用法提示", USAGE)
        except ValueError as exc:
            await self._notice(ctx, "这次还不能记录" if action in ("鹿", "戒鹿") else "稍等一下", str(exc), "发送「拼刀帮助」查看完整规则")
        except Exception:
            logger.exception("鹿历处理失败: {}", action)
            await self._notice(ctx, "暂时没处理好", "请稍后重试；记录以「鹿历」和「鹿鹿档案」为准。")

    @staticmethod
    def _target(ctx):
        message = getattr(ctx, "message", None)
        mentions = [str(seg.data.get("qq", "")) for seg in getattr(message, "message", [])
                    if seg.type == "at" and str(seg.data.get("qq", "")) != str(getattr(message, "self_id", ""))]
        if len(mentions) == 1 and re.fullmatch(r"[0-9]{1,18}", mentions[0]):
            return int(mentions[0])
        if not mentions and len(getattr(ctx, "args", [])) == 1 and re.fullmatch(r"[0-9]{1,18}", ctx.args[0]):
            return int(ctx.args[0])
        return 0

    @staticmethod
    def _day(token, today):
        """把单个日期词换算成日期：相对词、N天前、完整日期、省略年份的 MM-DD。"""
        token = token.strip()
        if token in RELATIVE_DAYS:
            return today - timedelta(days=RELATIVE_DAYS[token])
        match = re.fullmatch(r"([0-9]{1,2})天前", token)
        if match:
            return today - timedelta(days=int(match.group(1)))
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", token):
            try:
                return date.fromisoformat(token)
            except ValueError:
                raise ValueError("日期不存在，请使用 YYYY-MM-DD 格式。") from None
        match = re.fullmatch(r"([0-9]{1,2})-([0-9]{1,2})", token)
        if match:
            month, day = map(int, match.groups())
            try:
                value = date(today.year, month, day)
            except ValueError:
                raise ValueError("日期不存在，请使用 YYYY-MM-DD 格式。") from None
            if value <= today:
                return value
            # 只在跨年时（如元旦说 12-31）回退到上一年，其余按未来日期拒绝。
            last_year = value.replace(year=today.year - 1)
            if (today - last_year).days <= game.BACKFILL_DAYS:
                return last_year
            raise ValueError("不能记录未来的日期。")
        raise ValueError(USAGE)

    @classmethod
    def _days(cls, argument, today):
        """解析一次打卡涉及的所有日期，空格/逗号分隔，~ 表示闭区间。"""
        tokens = [token for token in re.split(r"[\s,，、]+", argument.strip()) if token]
        if not tokens:
            return [today]
        days = []
        for token in tokens:
            parts = re.split(r"[~～]", token)
            if len(parts) > 2:
                raise ValueError(USAGE)
            if len(parts) == 2:
                start, end = sorted(cls._day(part, today) for part in parts)
                span = (end - start).days + 1
                if span > game.BACKFILL_DAYS + 1:
                    raise ValueError(f"一次最多补记 {game.BACKFILL_DAYS} 天，请拆开分批发。")
                days.extend(start + timedelta(days=offset) for offset in range(span))
            else:
                days.append(cls._day(token, today))
        return sorted(set(days))

    @staticmethod
    def _caption(result, action, today):
        """把多天结算合并成一条文字：逐天结果、合计与未补原因。"""
        items = result["results"]
        if len(items) == 1 and not result["failed"]:
            line = items[0]["note"]
            if result["length"] is not None:
                line += f" 当前 {result['length'] / 100:.2f} cm。"
        else:
            line = f"补记 {len(items)} 天：" + " · ".join(
                f"{item['day'].strftime('%m-%d')} {item['note'].replace('：', ' ')}" for item in items)
            if result["length"] is not None:
                line += f"\n合计 {result['total'] / 100:+.2f} cm，当前 {result['length'] / 100:.2f} cm。"
            if result["failed"]:
                # 同一原因的未补日期合并成一组，多天失败时也不会刷屏。
                grouped = {}
                for item in result["failed"]:
                    grouped.setdefault(item["reason"].rstrip("。"), []).append(item["day"].strftime("%m-%d"))
                line += "\n未补：" + "；".join(
                    f"{'、'.join(days)}（{reason}）" for reason, days in grouped.items())
        if action == "戒鹿":
            reminder = random.choice(GUARD_QUESTIONS)
            if today not in {item["day"] for item in items}:
                # 补记时不把日期写进文字，只说「那天」。
                reminder = reminder.replace("今天", "那天")
            line += "\n" + reminder
        else:
            repeats = [item["times"] for item in items if item["times"] > 1]
            if repeats:
                line += "\n" + random.choice(DEER_REPEATS).replace("{n}", str(max(repeats)))
        return line

    async def _calendar(self, ctx, action, argument, group_id):
        today = game.local_today()
        if action == "鹿历":
            year, month = today.year, today.month
            if argument.strip():
                if not re.fullmatch(r"[0-9]{4}-[0-9]{1,2}", argument.strip()):
                    raise ValueError(USAGE)
                year, month = map(int, argument.strip().split("-"))
                if not 1 <= year <= 9999 or not 1 <= month <= 12:
                    raise ValueError("月份不存在，请使用 YYYY-MM 格式。")
            result = await game.calendar_data(ctx.user_id, today, year, month, action,
                                              ctx.sender_nickname, group_id)
            note = result["note"] or f"{year}年{month}月鹿历：已记录 {len(result['records'])} 天。"
            caption = note + (f" 当前 {result['length'] / 100:.2f} cm。" if result["length"] is not None else "")
            image = await asyncio.to_thread(render_calendar, year, month, result["records"], ctx.sender_nickname,
                                            today, game.STATUS_BY_ACTION.get(action, ""), stamp_date=today,
                                            length=result["length"], game_note=result["note"],
                                            backfills_used=result["backfills_used"],
                                            backfill_days=game.BACKFILL_DAYS, backfill_quota=game.BACKFILL_QUOTA)
        else:
            targets = self._days(argument, today)
            try:
                result = await game.checkin_days(ctx.user_id, targets, action, ctx.sender_nickname, group_id)
            except game.RepeatGuard:
                # 当天已经盖过月亮章：不落库、不改长度，只回一句吐槽。
                await self._send_text(ctx, random.choice(GUARD_TAUNTS))
                return
            target, year, month = result["target"], result["year"], result["month"]
            items = result["results"]
            if len(items) > 1 or result["failed"]:
                span = f"{items[0]['day']:%m-%d}" if len(items) == 1 else (
                    f"{items[0]['day']:%m-%d}～{items[-1]['day']:%m-%d}")
                note = f"补记 {len(items)} 天（{span}）"
            else:
                note = items[0]["note"]
            image = await asyncio.to_thread(render_calendar, year, month, result["records"], ctx.sender_nickname,
                                            today, game.STATUS_BY_ACTION.get(action, ""), stamp_date=target,
                                            length=result["length"], game_note=note,
                                            backfills_used=result["backfills_used"],
                                            backfill_days=game.BACKFILL_DAYS, backfill_quota=game.BACKFILL_QUOTA)
            caption = self._caption(result, action, today)
        # 多天补记也只发一张最终月历和一条汇总，不再按天逐条推送。
        await self._send_image(ctx, image)
        await self._send_text(ctx, caption)
