"""TRPG 跑团插件：AI 担任主持人（DM），支持群聊多人跑团和私聊单人冒险。

- 命令：剧本管理、开始/结束/继续跑团、建卡（支持跑团前预建）、掷骰、玩法帮助；
- 消息兜底（on_fallback）：群成员「引用（回复）当前剧情发言」即交给 AI DM 推进剧情；
  未建卡 / 未参团的群友会被**自动用群昵称建卡并纳入本团**，无需先发 #加入跑团；
- AI 工具：skill_check / dice_roll / apply_damage / sanity_check / update_scene /
  update_state / add_memory / update_npc / add_clue / set_flag；
- 长期记忆：每轮对话落库（重启不丢），角色卡库存于库表、开团自动带入；
- 提示词：来自 TRPG-AI-DM（MIT），规则系统 D&D5e / COC7e / 自定义。
"""

import asyncio
import json
from typing import Any

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

from app.core.logger import logger
from app.modules.qqbot.core.base import AI_TOOL_ATTR, AiToolContext, CommandContext, QQPlugin, ai_tool, command, get_ai_tool_context
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.trpg.service import TrpgStore
from app.utils.chat_models import build_chat_model

from .dice import apply_damage, check_coc, check_skill, coc_derived, dnd5e_derived, parse_roll, sanity_loss
from .prompts import (
    SUGGESTIONS_SYSTEM_PROMPT,
    _build_dm_prompt,
    build_opening_prompt,
    build_suggestions_prompt,
    parse_suggestion_lines,
)

# 规则系统中文名
SYSTEM_NAMES = {"dnd5e": "D&D 5e", "coc7e": "COC 7e", "custom": "自定义"}
# 每次交给 LLM 的历史消息条数（用户+AI 各计一条）
HISTORY_LIMIT = 40
# LLM 超时（秒）
LLM_TIMEOUT = 180.0

# 完整玩法说明（#跑团帮助 / AI 工具返回）
PLAY_GUIDE = (
    "🎲 TRPG 跑团玩法\n"
    "【开局】#跑团 <剧本名>（如 #跑团 迷雾庄园）—— 每个群聊或私聊同时只能开一团\n"
    "【参团】想玩就发 #加入跑团（自动用你的群昵称建卡）；\n"
    "        想自定义名字/属性发 #建卡 <角色名>。\n"
    "        ⚠️ 群聊需「引用（回复）当前剧情发言」，私聊直接发言即可行动；\n"
    "        未建卡的群友引用后会自动建卡并参团，随口聊天不受影响\n"
    "【行动】参团后直接在当前会话发言描述你要做的事（如「我撬开锈死的邮箱」）；\n"
    "        回复编号（如「1」）＝采用 DM 给出的「💡 DM 提示」；\n"
    "        「【建议行动】」是独立生成的备选方向，直接发言说出它即可\n"
    "【掷骰】#r 3d6 自由掷骰（3 个 6 面骰）、#r d20+3（20 面骰 +3）；\n"
    "        #ra 70 做 COC 技能检定（d100 对抗 70）\n"
    "【剧本】#剧本列表 看全部；#剧本 <名称> 看详情；\n"
    "        #创建剧本 <名称> <dnd5e|coc7e|custom> <简介> 自建剧本\n"
    "【其他】#跑团角色卡 查看角色；#继续跑团 查看进度；#跑团结束 结束本团"
)

# 会话 world_state 中记录「当前等待玩家引用回复的 DM 消息 ID」的键名。
# 下一段剧情只有玩家**引用（回复）这条消息**发言时才会推进，
# 避免群里任意发言都被当成行动、触发 DM 回合刷屏。
PENDING_MSG_KEY = "pending_msg_id"

# 内置经典剧本（首次加载、剧本表为空时初始化，供用户开箱即用）
DEFAULT_SCENARIOS: list[dict[str, str]] = [
    {
        "name": "哥布林的巢穴",
        "system": "dnd5e",
        "tone": "经典奇幻冒险",
        "summary": "边境村庄屡遭哥布林劫掠，村长悬赏勇士捣毁巢穴。",
        "outline": (
            "开端：接受村长委托，勘察被袭的商队营地\n"
            "发展：沿血迹与足迹追踪，发现地道入口\n"
            "转折：地道分岔——一侧是囚禁村民的牢笼，一侧通向首领巢穴\n"
            "高潮：与哥布林首领及其座狼对峙，救出被掳村民\n"
            "结局：带着赏金与村民回村，或揭开劫掠背后另有主使"
        ),
        "world_setting": (
            "剑与魔法的边境之地：橡木镇坐落在古森边缘，商道穿过林间。"
            "近半月三支商队失踪，镇上人心惶惶。古老森林下埋着一片废弃的矮人地道，"
            "如今被哥布林占据——潮湿、低矮、遍布绳梯与陷阱。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 村长 加尔文（焦急，隐瞒了商队与哥布林有旧交易）\n"
            "- 哥布林首领 嘶爪（狡猾，会说蹩脚通用语，手里有人质）\n"
            "关键线索：被袭商队营地有拖拽痕迹；地道入口藏在一块松动的石板下；"
            "地道的矮人浮雕暗示此处曾封印某物。\n"
            "节奏：开场给一次可选战斗（2-3 只哥布林），中段留一个可谈判的机会，"
            "高潮给首领+座狼的硬仗；允许玩家用潜行/谈判等非战斗方式解决。"
        ),
    },
    {
        "name": "迷雾庄园",
        "system": "coc7e",
        "tone": "克苏鲁恐怖",
        "summary": "一封来自亡故旧友的信，把调查员引向浓雾深处的庄园。",
        "outline": (
            "开端：收到七年前已故旧友的来信，连夜驱车赶往马什庄园\n"
            "发展：从看门人处取钥匙，进入庄园，发现主人一家早已离奇失踪\n"
            "转折：书房与地下室揭开家族与「深潜者」的旧约\n"
            "高潮：午夜，庄园地下的仪式重启，直面不可名状之物\n"
            "结局：烧毁祭坛 / 封住地窖逃生，或屈服于召唤"
        ),
        "world_setting": (
            "1926 年 10 月，马萨诸塞州金斯波特以北。马什庄园自七年前灭门后废弃，"
            "近日却有人收到已故旧友马什的亲笔信。庄园笼罩在浓雾与海腥味中，"
            "崖下有通往海湾的密道，镇民对马什家讳莫如深。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 看门人 老沃伦（沉默，手上有旧伤，知情但不敢说，午夜前会离开）\n"
            "- 镇上酒馆老板娘 玛莎（健谈，能提供马什家与镇子的旧事，但会劝你回头）\n"
            "关键线索：三日前报纸的讣告；信封上无邮戳；书房的家族画像少了一幅；"
            "地窖门后有海腥味与唱诵声；阁楼日记记录「第一次献祭」。\n"
            "恐怖节奏：先给日常的「不对劲」（雾、甜腐味、雾笛节奏），再给局部异象"
            "（镜中多一个人影、湿脚印从墙内走出），最后才触及神话生物；"
            "SAN 检定在目睹异象与真相时触发。\n"
            "时间线：玩家午夜前未离开庄园，仪式即启动。"
        ),
    },
    {
        "name": "星港迷航",
        "system": "custom",
        "tone": "科幻悬疑",
        "summary": "飞船在深空失联，船员醒来发现记忆出现空白。",
        "outline": (
            "开端：从冷冻舱苏醒，发现船员人数不对、记忆断片\n"
            "发展：排查故障，发现航行日志被删改，收到不明来源信号\n"
            "转折：一名「同伴」行为异常，指向一段被抹去的决定\n"
            "高潮：抉择——返航、追踪信号源，还是处理船上的「那件事」\n"
            "结局：抵达信号源，或带着真相与代价返航"
        ),
        "world_setting": (
            "遥远的未来，探索船「夜枭号」在未知星域失联三年后突然苏醒。"
            "飞船部分系统损毁，重力不稳，舷窗外是一片没有星光的黑。"
            "船上有 5 个冷冻舱，却只有 4 个人醒来。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 工程师 凯（技术过硬，隐瞒了对船体的私自改动）\n"
            "- 领航员 维拉（冷静，记得一点别人不记得的事）\n"
            "关键线索：航行日志被删改的时间戳；冷冻舱 5 号的破损舱盖；"
            "货舱里多出的、不属于本船的设备；信号内容是被拆解的人类语言。\n"
            "节奏：以「谁动了飞船」的悬疑推进，逐步揭示三年前船上发生过的抉择与牺牲。"
        ),
    },
    # ── 以下 4 条为「经典剧本参考」（对应上游 TRPG-AI-DM 的 classic_scenarios.py，
    #    仅收录公开/免费剧本的名称与简介，不含受版权保护的完整正文；可自行获取原版）──
    {
        "name": "闹鬼宅邸",
        "system": "coc7e",
        "tone": "克苏鲁恐怖",
        "summary": "1920 年代波士顿，调查员受托调查一座闹鬼宅邸，最终发现地下邪教仪式与旧日支配者的痕迹。（参考：COC 7e 官方免费快速规则 The Haunting）",
        "outline": (
            "开端：受房东/亲属委托，调查 Corbitt 宅邸的怪异事件并收集线索\n"
            "发展：宅邸中的灵异现象逐步升级，地下室祭坛与 Corbitt 的真相浮现\n"
            "高潮：阻止邪教徒仪式，面对 Corbitt 的亡灵，或及时逃离宅邸"
        ),
        "world_setting": (
            "1920 年代波士顿的旧城区，一栋租不出去的三层砖房。"
            "前租客精神崩溃、夜半怪声、墙上浮现的低语，让房主不得不请人来看。"
            "地下室里封着一间不属于这栋房子的房间。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 房主 麦克塔维什（只想把房子脱手，知情但避重就轻）\n"
            "- 精神失常的前租客（能给出零碎而关键的暗示）\n"
            "关键线索：地下室的封印墙；一本拉丁文笔记；Corbitt 的旧照片。\n"
            "恐怖节奏：先给「房子在动」的细节（门自己合上、床垫下有东西），"
            "再给灵异升级（悬浮的小刀、浮现的文字），最后才直面亡灵与祭坛。\n"
            "理智检定在目睹灵异与真相时触发；允许调查员用火烧/驱散等方式收尾。"
        ),
    },
    {
        "name": "德里安古墓",
        "system": "dnd5e",
        "tone": "史诗奇幻",
        "summary": "一座被遗忘的古老墓穴，哥布林掳走了铁匠的女儿，冒险者必须深入墓穴营救。（参考：Matt Colville 免费示例冒险 The Delian Tomb）",
        "outline": (
            "开端：村庄求助——铁匠的女儿被哥布林掳走\n"
            "发展：追踪至德里安古墓，墓穴内遍布机关与哥布林伏击\n"
            "高潮：击败哥布林首领，救出人质，并揭开古墓的历史"
        ),
        "world_setting": (
            "边境村庄外的一片荒原，散落着古代德里安骑士团的石雕。"
            "古墓入口藏在半塌的祭坛之后，墓道里有守卫石像、绊索与翻板。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 铁匠 老德里安（焦急，愿以传家之物酬谢）\n"
            "- 哥布林首领（傲慢，把人质当作与「更大的东西」交易的筹码）\n"
            "关键线索：古墓石壁上的骑士团铭文；被撬开的石棺；人质被关的祭殿。\n"
            "节奏：追踪（一次生存/察觉检定）→ 墓道机关与伏击 → 首领战。"
            "鼓励玩家用潜行、破门、谈判等多种方式通关；机关可被察觉并解除。"
        ),
    },
    {
        "name": "醉人佳酿",
        "system": "dnd5e",
        "tone": "轻松幽默",
        "summary": "酒馆老板的配方被盗，冒险者进入地下酒窖追查一只巨大的老鼠与隐藏的炼金实验室。（参考：Winghorn Press 免费入门冒险 A Most Potent Brew）",
        "outline": (
            "开端：酒馆老板请求找回失窃的酿酒配方\n"
            "发展：地下酒窖里的巨型老鼠与运转中的炼金装置\n"
            "高潮：击败鼠王，取回配方，顺带发现酒窖深处的秘密"
        ),
        "world_setting": (
            "一座热闹小镇的旧酒馆，地窖比看上去深得多——穿过酒桶堆是一段砖砌下水道，"
            "尽头竟藏着一间仍在冒泡的炼金实验室。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 酒馆老板 布鲁姆（话多、抠门、其实很仗义）\n"
            "- 炼金学徒（偷配方想自立门户，被老鼠吓破了胆）\n"
            "关键线索：地窖地面上的鼠洞；被咬烂的配方残页；实验室里未完成的蒸馏装置。\n"
            "节奏：以轻松冒险为主，战斗难度偏低，多留搞笑桥段与可用道具；"
            "允许玩家用陷阱、食物诱捕或直接谈判解决问题。"
        ),
    },
    {
        "name": "阿斯塔巴疯屋",
        "system": "dnd5e",
        "tone": "黑暗奇幻",
        "summary": "一位疯癫法师的庄园被魔法扭曲，冒险者进入寻找失踪的商队。（参考：D&D Adventurers League 免费公开冒险 The Mad Manor of Astabar）",
        "outline": (
            "开端：商队在阿斯塔巴庄园附近失踪\n"
            "发展：庄园内遍布魔法陷阱与被扭曲的空间\n"
            "高潮：面对疯法师阿斯塔巴的幻象与真相"
        ),
        "world_setting": (
            "荒原上一座造型不合常理的庄园：楼梯通向天花板，走廊会自己延长，"
            "房间在你不看时会换位置。这里是疯法师阿斯塔巴的「实验场」。"
        ),
        "system_prompt": (
            "关键 NPC：\n"
            "- 疯法师 阿斯塔巴（把闯入者当作实验品，说话跳跃且自相矛盾）\n"
            "- 失踪的商队幸存者（被关在「不会重复出现两次」的房间里）\n"
            "关键线索：庄园门口的传送法阵；会自己书写的日志；被镜像困住的房间。\n"
            "节奏：用「空间不对劲」制造悬疑，每一幕给一个新规则怪象；"
            "高潮给幻象与真相的二选一，鼓励玩家用智取而非硬拼。"
        ),
    },
]


class TrpgPlugin(QQPlugin):
    """TRPG 跑团插件"""

    # 跑团靠「引用本段剧情发言」推进，而 QQ 客户端「回复」会自动带上 @机器人。
    # 声明后，框架会放行「@机器人 + 引用」的消息进入 on_fallback（见 core/base.py）。
    accepts_at_reply = True
    accepts_private = True

    @staticmethod
    def _session_key(ctx) -> int:
        # 复用有符号 BIGINT：正数为群号，负数为私聊 QQ，避免群/人同号串团。
        return int(ctx.group_id) if ctx.is_group else -int(ctx.user_id)

    def __init__(self, meta: Any, context: Any) -> None:
        super().__init__(meta, context)
        self._locks: dict[int, asyncio.Lock] = {}  # session_id -> 每会话串行锁（防并发状态损坏）

    async def on_load(self) -> None:
        """按名补齐缺失的内置剧本（已存在同名的不覆盖，便于版本升级时增量新增）。"""
        logger.info("TRPG 插件已加载（引用触发 v3：引用当前剧情发言即行动，未建卡者自动建卡参团）")
        try:
            existing = {s.name for s in await TrpgStore.list_all_scenarios()}
            added = 0
            for data in DEFAULT_SCENARIOS:
                if data["name"] in existing:
                    continue
                await TrpgStore.create_scenario(dict(data))
                added += 1
            if added:
                logger.info("TRPG 内置剧本补充 {} 个（共 {} 个）", added, len(DEFAULT_SCENARIOS))
        except Exception:  # noqa: BLE001
            logger.exception("TRPG 内置剧本初始化失败")

    # ═══════════════════════════════════════════════════════════
    # 命令
    # ═══════════════════════════════════════════════════════════

    @command("剧本列表", help="查看所有可用剧本")
    async def cmd_scenario_list(self, ctx: CommandContext) -> str:
        scenarios = await TrpgStore.list_enabled_scenarios()
        if not scenarios:
            return "还没有可用剧本，去后台「TRPG剧本」页或 #创建剧本 添加吧"
        lines = [f"可用剧本（{len(scenarios)} 个）："]
        for s in scenarios:
            lines.append(f"- {s.name}（{SYSTEM_NAMES.get(s.system, s.system)}）{(' · ' + s.tone) if s.tone else ''}")
        lines.append("发送 #跑团 <剧本名> 开始，或 #剧本 <名称> 查看详情")
        return "\n".join(lines)

    @command("剧本", help="查看某个剧本的详情", usage="#剧本 <名称>")
    async def cmd_scenario_detail(self, ctx: CommandContext) -> str:
        if not ctx.args:
            return "用法：#剧本 <名称>"
        name = " ".join(ctx.args)
        scenario = await TrpgStore.get_scenario_by_name(name)
        if scenario is None:
            return f"没有找到剧本「{name}」，用 #剧本列表 查看可用剧本"
        return (
            f"📖 {scenario.name}（{SYSTEM_NAMES.get(scenario.system, scenario.system)}）\n"
            f"风格：{scenario.tone or '—'}\n"
            f"简介：{scenario.summary or '—'}\n"
            f"主线：{scenario.outline or '—'}"
        )

    @command("创建剧本", help="自己创建一个剧本", usage="#创建剧本 <名称> <dnd5e|coc7e|custom> <简介>")
    async def cmd_create_scenario(self, ctx: CommandContext) -> str:
        if len(ctx.args) < 2:
            return "用法：#创建剧本 <名称> <dnd5e|coc7e|custom> <简介>\n示例：#创建剧本 迷雾庄园 coc7e 调查员夜探闹鬼庄园"
        name = ctx.args[0]
        system = ctx.args[1] if ctx.args[1] in SYSTEM_NAMES else "custom"
        summary = " ".join(ctx.args[2:]) if len(ctx.args) > 2 else ""
        if await TrpgStore.get_scenario_by_name(name) is not None:
            return f"剧本「{name}」已存在，换个名字吧"
        await TrpgStore.create_scenario(
            {"name": name, "system": system, "summary": summary, "creator_user_id": ctx.user_id}
        )
        return f"✅ 剧本「{name}」已创建（{SYSTEM_NAMES.get(system, system)}）。可继续用 #创建剧本 补充设定，或 #跑团 {name} 直接开始"

    @command("跑团", help="开始跑团，每个群聊或私聊同时只能开一团", usage="#跑团 <剧本名>")
    async def cmd_run(self, ctx: CommandContext) -> str | None:
        group_id = self._session_key(ctx)
        if ctx.args and ctx.args[0] == "结束":
            # 兼容带空格的 `#跑团 结束`；推荐用 `#跑团结束`
            await self._end_session(ctx, group_id)
            return None
        if not ctx.args:
            await ctx.reply("用法：#跑团 <剧本名> 开始跑团，或 #跑团结束")
            return None
        name = " ".join(ctx.args)
        if await TrpgStore.get_active_session(group_id) is not None:
            await ctx.reply("当前会话已有进行中的跑团，先 #跑团结束 再开新团")
            return None
        scenario = await TrpgStore.get_scenario_by_name(name)
        if scenario is None:
            await ctx.reply(f"没有找到剧本「{name}」，用 #剧本列表 查看")
            return None
        session = await TrpgStore.start_session(group_id, scenario.id, ctx.user_id)
        # 发起者自动参团：记入名单，并优先带入卡库中同规则系统的卡（否则用群昵称新建）
        await self._add_player(session.id, ctx.user_id)
        char = await self._ensure_character(session.id, ctx.user_id, scenario.system, ctx.sender_nickname)
        char_info = self._format_char(char)
        # 生成开场白，并附上「建议行动」（与 DM 自己的「💡 DM 提示」并列）
        opening = await self._generate_opening(scenario, char_info)
        opening = await self._with_suggestions(opening, scene="", player_input="", char_info=char_info)
        resp = await ctx.reply(f"🎲 跑团开始！剧本《{scenario.name}》\n\n{opening}")
        # 开局消息即「当前待引用消息」：玩家须引用它发言才会推进剧情
        async with self._lock_for(session.id):
            await self._set_pending(session.id, resp)
        return None

    @command("跑团帮助", help="跑团玩法与全部命令说明", usage="#跑团帮助")
    async def cmd_help(self, ctx: CommandContext) -> str:
        return PLAY_GUIDE

    @command("加入跑团", help="加入当前会话进行中的跑团", usage="#加入跑团")
    async def cmd_join(self, ctx: CommandContext) -> str | None:
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            await ctx.reply("当前会话没有进行中的跑团，用 #跑团 <剧本名> 开团")
            return None
        scenario = await TrpgStore.get_scenario(session.scenario_id)
        system = scenario.system if scenario else "dnd5e"
        if self._is_player(session, ctx.user_id) and await TrpgStore.get_character(session.id, ctx.user_id) is not None:
            await ctx.reply("你已经参团了，直接在当前会话发言即可行动；用 #跑团角色卡 查看角色")
            return None
        await self._add_player(session.id, ctx.user_id)
        char = await self._ensure_character(session.id, ctx.user_id, system, ctx.sender_nickname)
        await ctx.reply(
            f"✅ 已加入《{scenario.name if scenario else '本团'}》（{SYSTEM_NAMES.get(system, system)}）\n"
            f"{self._format_char_card(char)}\n\n"
            "直接在当前会话发言即可行动；想改名字发 #建卡 <新名>。"
        )
        return None

    @command("继续跑团", help="查看/继续当前会话进行中的跑团", usage="#继续跑团")
    async def cmd_resume(self, ctx: CommandContext) -> str | None:
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            await ctx.reply("当前会话没有进行中的跑团，用 #跑团 <剧本名> 开新团")
            return None
        scenario = await TrpgStore.get_scenario(session.scenario_id)
        scene = session.current_scene or "（尚未记录场景）"
        await ctx.reply(
            f"📖 继续《{scenario.name if scenario else '未知剧本'}》\n"
            f"当前场景：{scene}\n\n"
            "直接在当前会话发言继续行动，或发 #跑团帮助 看玩法。"
        )
        return None

    @command("跑团结束", help="结束当前会话的跑团", usage="#跑团结束")
    async def cmd_end(self, ctx: CommandContext) -> str | None:
        await self._end_session(ctx, self._session_key(ctx))
        return None

    async def _end_session(self, ctx: CommandContext, group_id: int) -> None:
        """结束当前会话进行中的跑团（含历史残留的多个会话），并清理其对话历史与串行锁。"""
        if await TrpgStore.get_active_session(group_id) is None:
            await ctx.reply("当前会话没有进行中的跑团")
            return
        ended_ids = await TrpgStore.end_active_sessions(group_id)
        for session_id in ended_ids:
            self._locks.pop(session_id, None)
            try:
                await TrpgStore.clear_messages(session_id)
            except Exception:  # noqa: BLE001
                logger.exception("清理 TRPG 对话历史失败: session={}", session_id)
        await ctx.reply("🏁 跑团已结束，感谢各位冒险者")

    @command("建卡", help="创建你的角色卡（属性/HP/SAN）", usage="#建卡 <角色名> [dnd5e|coc7e|custom]")
    async def cmd_create_char(self, ctx: CommandContext) -> str | None:
        if not ctx.args:
            await ctx.reply("用法：#建卡 <角色名>（跑团中）\n或 #建卡 <角色名> <dnd5e|coc7e|custom> 开团前预建，开团自动带入")
            return None
        name = ctx.args[0][:64]
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is not None:
            scenario = await TrpgStore.get_scenario(session.scenario_id)
            system = scenario.system if scenario else "dnd5e"
        else:
            system = ctx.args[1] if len(ctx.args) > 1 and ctx.args[1] in SYSTEM_NAMES else "dnd5e"

        card = self._build_card(system, name)
        # 写入角色卡库（跨会话复用）
        await TrpgStore.upsert_library_character(ctx.user_id, system, card)

        if session is None:
            await ctx.reply(
                f"✅ 角色「{name}」已存入你的卡库（{SYSTEM_NAMES.get(system, system)}）。\n"
                "开团后会自动带入，无需重建；用 #跑团角色卡 随时查看。"
            )
            return None

        await self._add_player(session.id, ctx.user_id)
        existing = await TrpgStore.get_character(session.id, ctx.user_id)
        if existing is not None:
            await TrpgStore.update_character(existing.id, **card)
            await ctx.reply(f"✅ 角色「{name}」已更新并带入本团。之后在当前会话发言即可行动")
            return None
        await TrpgStore.create_character({"session_id": session.id, "user_id": ctx.user_id, **card})
        await ctx.reply(f"✅ 角色「{name}」已创建并加入本团。之后在当前会话发言即可由 DM 主持你的冒险")
        return None

    @command("跑团角色卡", help="查看跑团角色卡与属性", usage="#跑团角色卡")
    async def cmd_char(self, ctx: CommandContext) -> str:
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        char = await TrpgStore.get_character(session.id, ctx.user_id) if session is not None else None
        if char is None:
            char = await TrpgStore.get_latest_library_character(ctx.user_id)
        if char is None:
            return "你还没有角色卡，用 #建卡 <角色名> 创建"
        prefix = "" if session is not None else "（来自卡库，开团后自动带入）\n"
        return prefix + self._format_char_card(char)

    @command("r", help="掷骰子（通用），如 #r 3d6、#r d20+3", usage="#r 3d6 或 #r d20+3")
    async def cmd_roll(self, ctx: CommandContext) -> str:
        if not ctx.args:
            return "用法：#r <骰子表达式>，如 #r 3d6、#r d20+3、#r 4d6k3"
        expr = "".join(ctx.args)
        desc, total, rolls = parse_roll(expr)
        detail = f"（{'+'.join(str(r) for r in rolls)}）" if rolls else ""
        return f"🎲 {desc} = {total} {detail}"

    @command("ra", help="COC 技能检定：d100 对抗技能值，如 #ra 70", usage="#ra <技能值>")
    async def cmd_coc_check(self, ctx: CommandContext) -> str:
        if not ctx.args:
            return "用法：#ra <技能值>，如 #ra 70（COC 7e 剧本专用）"
        try:
            skill = int(ctx.args[0])
        except ValueError:
            return "技能值必须是数字"
        result = check_coc(skill)
        line = f"🎲 d100 = {result['roll']} / {skill} → {result['level']}"
        # #ra 是 COC 7e 专属；当前剧本不是 COC 时给出改用建议
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        scenario = await TrpgStore.get_scenario(session.scenario_id) if session is not None else None
        if scenario is not None and scenario.system != "coc7e":
            name = SYSTEM_NAMES.get(scenario.system, scenario.system)
            line += f"\n（提示：本团是 {name}，检定请用 #r d20+调整值 对抗 DC）"
        return line

    # ═══════════════════════════════════════════════════════════
    # 消息兜底：AI DM 主持
    # ═══════════════════════════════════════════════════════════

    async def on_fallback(self, ctx: AiToolContext) -> bool:
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return False
        text = (getattr(ctx.message, "plain_text", "") or "").strip()
        if not text:
            return False
        # 顺序很关键：**先确认引用了当前剧情，再谈接纳玩家**。
        # 若反过来（先建卡后校验），群里随口聊一句的人也会被自动建卡、占掉参团名额。
        pending = self._pending_msg_id(session)
        replied = self._reply_to_id(ctx)
        if pending is not None:
            if ctx.is_group and replied != pending:
                logger.info(
                    "TRPG 忽略未引用当前提示的发言: group={} user={} 引用={} 待引用={}",
                    ctx.group_id, ctx.user_id, replied, pending,
                )
                return False
        elif not self._is_player(session, ctx.user_id):
            # 无待引用消息（旧会话 / 发送失败降级）时无从校验引用，
            # 此时只放行名单内玩家，避免任何群友随口一句都被当成行动。
            logger.info(
                "TRPG 忽略非参团发言(无待引用): group={} user={} | 名单={}",
                ctx.group_id, ctx.user_id, self._players(session),
            )
            return False
        # 引用校验通过 = 这是一次「针对当前剧情的回复」。未参团 / 无角色卡的群友
        # 无需先发 #加入跑团：此处自动建卡并纳入名单，随后照常执行其行动。
        new_char = await self._auto_join(ctx, session)
        await self._dm_turn(ctx, session, text, new_char=new_char)
        return True

    async def _auto_join(self, ctx: AiToolContext, session: Any) -> Any | None:
        """把「引用剧情发言」的群友自动纳入本团：补参团名单 + 用群昵称建卡。

        返回**本次才拿到卡**的角色（供回复里提示一次）；本来就是本团老玩家则返回 None。
        调用方须已完成引用校验，确保不会把随口聊天的人拉进团。
        """
        is_player = self._is_player(session, ctx.user_id)
        had_char = await TrpgStore.get_character(session.id, ctx.user_id) is not None
        if is_player and had_char:
            return None  # 本团老玩家，无需任何处理
        scenario = await TrpgStore.get_scenario(session.scenario_id)
        system = scenario.system if scenario else "dnd5e"
        await self._add_player(session.id, ctx.user_id)
        char = await self._ensure_character(session.id, ctx.user_id, system, ctx.sender_nickname)
        if had_char:
            return None  # 已有卡、仅名单缺失，静默补齐即可
        logger.info(
            "TRPG 自动接纳新玩家: group={} user={} 昵称={} 角色={}",
            ctx.group_id, ctx.user_id, ctx.sender_nickname, getattr(char, "name", None),
        )
        return char

    async def _dm_turn(
        self, ctx: AiToolContext, session: Any, player_input: str, *, new_char: Any = None
    ) -> None:
        # 每会话串行：同一群的多个玩家并发发言时，避免世界状态/历史交错损坏
        async with self._lock_for(session.id):
            session = await TrpgStore.get_session(session.id) or session
            scenario = await TrpgStore.get_scenario(session.scenario_id)
            if scenario is None:
                await TrpgStore.end_session(session.id)
                await ctx.reply("剧本已不存在，跑团自动结束")
                return

            # 走到这里说明玩家已「引用当前剧情发言」（on_fallback 已校验）。
            # 名单与角色卡通常已由 _auto_join 备好；这里 create=True 仅作兜底补建，
            # 避免因并发 / 建卡失败而静默吞掉玩家的行动。
            char = await self._ensure_character(
                session.id, ctx.user_id, scenario.system, ctx.sender_nickname, create=True
            )
            if char is None:
                logger.warning("TRPG 玩家建卡失败，已跳过: session={} user={}", session.id, ctx.user_id)
                return
            char_info = self._format_char(char)

            world_state = session.world_state or "{}"
            scenario_dict = {
                "name": scenario.name,
                "system": scenario.system,
                "tone": scenario.tone,
                "summary": scenario.summary,
                "outline": scenario.outline,
                "world_setting": scenario.world_setting,
                "system_prompt": scenario.system_prompt,
            }
            system_prompt = _build_dm_prompt(
                scenario.system,
                scenario=scenario_dict,
                char_info=char_info,
                world_state=world_state,
                player_input=player_input,
            )

            history = await self._load_history(session.id)
            user_line = f"{ctx.sender_nickname}：{player_input}"
            reply = await self._call_dm(scenario.system, system_prompt, history, user_line)

            # 落库只存 DM 自身输出（「建议行动」是子 Agent 产物，不进 DM 历史）
            try:
                await TrpgStore.append_message(session.id, "user", user_line, nickname=ctx.sender_nickname)
                await TrpgStore.append_message(session.id, "assistant", reply)
            except Exception:  # noqa: BLE001
                logger.exception("TRPG 对话历史落库失败: session={}", session.id)

            visible = await self._with_suggestions(
                reply, scene=session.current_scene or "", player_input=player_input, char_info=char_info
            )
            if new_char is not None:
                # 自动建卡的玩家还不知道自己是谁：在回复开头点明一次（仅首次，不重复打扰）
                visible = f"🎴 已自动为你建卡并参团：{self._format_char(new_char)}\n\n{visible}"
            resp = await ctx.reply(visible)
            # 本段剧情消息成为新的「待引用消息」；下一段须由玩家引用它触发
            # （此处已在 _lock_for(session.id) 内，故 _set_pending 不再自行加锁）
            await self._set_pending(session.id, resp)

    # ── 参团名单（存于会话 world_state.players，无需建表即可热重载生效） ──

    @staticmethod
    def _players(session: Any) -> list[int]:
        """读取本团参团名单（QQ 号列表）。"""
        try:
            state = json.loads(session.world_state or "{}")
            players = state.get("players")
            return [int(p) for p in players] if isinstance(players, list) else []
        except (json.JSONDecodeError, TypeError, ValueError):
            return []

    # ── 当前待玩家引用回复的 DM 消息（存于 world_state，重启/热重载不丢） ──

    @staticmethod
    def _pending_msg_id(session: Any) -> int | None:
        """读取本会话「当前等待玩家引用回复」的 DM 消息 ID（无则 None）。"""
        try:
            value = json.loads(session.world_state or "{}").get(PENDING_MSG_KEY)
            return int(value) if value else None
        except (json.JSONDecodeError, TypeError, ValueError):
            return None

    @staticmethod
    def _reply_to_id(ctx: AiToolContext) -> int | None:
        """提取本条消息所引用的消息 ID（OneBot ``reply`` 段；未引用返回 None）。"""
        for seg in getattr(ctx.message, "message", None) or []:
            if getattr(seg, "type", "") == "reply":
                raw = (getattr(seg, "data", None) or {}).get("id")
                try:
                    return int(raw) if raw is not None else None
                except (TypeError, ValueError):
                    return None
        return None

    async def _set_pending(self, session_id: int, resp: Any) -> None:
        """把刚发出的 DM 消息记为「待玩家引用回复」的目标。

        调用方须已持有 ``_lock_for(session_id)``（本方法自身不加锁，避免自锁死）。
        会重新读取会话，以保留 AI 工具并发写入的其它 world_state 字段；
        拿不到消息 ID（发送异常 / 协议差异）时清除约束，避免玩家永远无法推进。
        """
        session = await TrpgStore.get_session(session_id)
        if session is None:
            return
        try:
            state = json.loads(session.world_state or "{}")
        except (json.JSONDecodeError, TypeError):
            state = {}
        message_id = getattr(resp, "sent_message_id", None)
        if message_id:
            state[PENDING_MSG_KEY] = int(message_id)
        else:
            state.pop(PENDING_MSG_KEY, None)
        await TrpgStore.update_session(session_id, world_state=json.dumps(state, ensure_ascii=False)[:8000])

    def _is_player(self, session: Any, user_id: int) -> bool:
        """是否为本团玩家：发起者始终算；其余以参团名单为准。

        注意 owner_user_id 为 0 时不算「所有人都是发起者」（否则 user_id=0 的异常消息会被误判）。
        """
        uid = int(user_id)
        owner = int(getattr(session, "owner_user_id", 0) or 0)
        if owner and uid == owner:
            return True
        return uid in self._players(session)

    async def _add_player(self, session_id: int, user_id: int) -> None:
        """把玩家加入参团名单（持会话锁，避免与 DM 回合的状态写回冲突）。"""
        async with self._lock_for(session_id):
            session = await TrpgStore.get_session(session_id)
            if session is None:
                return
            state = json.loads(session.world_state or "{}")
            players = state.setdefault("players", [])
            if int(user_id) not in [int(p) for p in players]:
                players.append(int(user_id))
                await TrpgStore.update_session(session_id, world_state=json.dumps(state, ensure_ascii=False)[:8000])

    async def _ensure_character(self, session_id: int, user_id: int, system: str, nickname: str, *, create: bool = True) -> Any:
        """确保玩家在本会话有一张角色卡（参团入口统一走这里）。

        顺序：会话内已有 → 直接返回；否则卡库中同规则系统的卡带入；再否则（``create=True``）
        用群昵称新建。``create=False`` 时**绝不新建**角色卡，缺卡返回 None（供 DM 回合做防御）。
        """
        char = await TrpgStore.get_character(session_id, user_id)
        if char is not None:
            return char
        lib = await TrpgStore.get_library_character(user_id, system)
        if lib is not None:
            await TrpgStore.create_character(
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "name": lib.name,
                    "system": lib.system,
                    "attributes": lib.attributes,
                    "hp": lib.hp,
                    "hp_max": lib.hp_max,
                    "mp": lib.mp,
                    "mp_max": lib.mp_max,
                    "san": lib.san,
                    "san_max": lib.san_max,
                    "skills": lib.skills,
                    "inventory": lib.inventory,
                }
            )
        elif create:
            name = (nickname or str(user_id))[:64]
            await TrpgStore.create_character(
                {"session_id": session_id, "user_id": user_id, **self._build_card(system, name)}
            )
        else:
            return None
        return await TrpgStore.get_character(session_id, user_id)

    def _lock_for(self, session_id: int) -> asyncio.Lock:
        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        return lock

    @staticmethod
    async def _load_history(session_id: int) -> list[dict[str, str]]:
        """从数据库读取最近历史（持久化长期记忆）。"""
        rows = await TrpgStore.list_recent_messages(session_id, HISTORY_LIMIT)
        return [{"role": r.role, "content": r.content} for r in rows]

    # ═══════════════════════════════════════════════════════════
    # AI DM 调用
    # ═══════════════════════════════════════════════════════════

    async def _generate_opening(self, scenario: Any, char_info: str = "") -> str:
        prompt = build_opening_prompt(scenario.system)
        try:
            prompt = prompt.format(character_info=char_info or "（由玩家自行建卡）", backstory="", world_context=scenario.world_setting or scenario.summary)
        except (KeyError, ValueError):
            pass
        return await self._call_llm(prompt, "请为冒险写开场白（不要建角色卡，等待玩家行动）")

    async def _call_dm(self, system: str, system_prompt: str, history: list[dict], player_input: str) -> str:
        llm = await self._get_llm()
        if llm is None:
            return "AI 未配置（请在机器人管理配置模型与令牌）"
        config = await QqBotService.instance().get_ai_runtime_config()
        tools = self._build_tools() if config and config.get("tools_enabled", True) else []
        agent = create_agent(llm, tools, system_prompt=system_prompt)
        messages = [*history, {"role": "user", "content": player_input}]
        try:
            result = await agent.ainvoke({"messages": messages})
        except Exception as e:  # noqa: BLE001
            logger.exception("TRPG DM 调用失败")
            return f"（DM 走神了：{e}）"
        for msg in reversed(result.get("messages", [])):
            if isinstance(msg, AIMessage) and msg.text.strip():
                return msg.text.strip()
        return "（DM 沉默了一瞬）"

    async def _call_llm(self, system_prompt: str, user_prompt: str) -> str:
        llm = await self._get_llm()
        if llm is None:
            return "AI 未配置（请在机器人管理配置模型与令牌）"
        try:
            resp = await llm.ainvoke([{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}])
            return resp.text.strip()
        except Exception as e:  # noqa: BLE001
            logger.exception("TRPG LLM 调用失败")
            return f"（DM 暂时无法回应：{e}）"

    async def _with_suggestions(self, reply: str, *, scene: str, player_input: str, char_info: str) -> str:
        """在 DM 回复后追加「建议行动」——独立第二次 LLM 调用（对齐上游 suggestions 技能包）。

        上游由专门的子 Agent 生成 2-4 条短选项（``- `` 开头、≤25 字），与 DM 自己的
        「💡 DM 提示」并列展示。这里生成失败时静默降级为原回复，不影响主线。
        """
        try:
            user_prompt = build_suggestions_prompt(scene=scene, player_input=player_input, dm_reply=reply, char_info=char_info)
            raw = await self._call_llm(SUGGESTIONS_SYSTEM_PROMPT, user_prompt)
        except Exception:  # noqa: BLE001
            logger.exception("TRPG 建议行动生成失败")
            return reply
        # 降级：LLM 未配置 / 调用异常时 _call_llm 返回带括号的提示语，不当作选项
        if not raw or raw.startswith("（") or "未配置" in raw:
            return reply
        options = parse_suggestion_lines(raw)
        if not options:
            return reply
        return reply + "\n\n【建议行动】\n" + "\n".join(f"- {o}" for o in options)

    async def _get_llm(self) -> BaseChatModel | None:
        config = await QqBotService.instance().get_ai_runtime_config()
        if not config or not config.get("api_key") or not config.get("model"):
            return None
        timeout = min(90.0, float(config.get("ai_timeout") or LLM_TIMEOUT))
        return build_chat_model(config, timeout=timeout)

    def _build_tools(self) -> list[StructuredTool]:
        tools: list[StructuredTool] = []
        methods = (
            self.tool_dice_roll,
            self.tool_skill_check,
            self.tool_apply_damage,
            self.tool_sanity_check,
            self.tool_update_scene,
            self.tool_update_state,
            self.tool_add_memory,
            self.tool_update_npc,
            self.tool_add_clue,
            self.tool_set_flag,
        )
        for method in methods:
            spec = getattr(method, AI_TOOL_ATTR, None)
            name = spec.name if spec else method.__name__
            description = spec.description if spec else ""
            tools.append(StructuredTool.from_function(coroutine=method, name=name, description=description))
        return tools

    # ═══════════════════════════════════════════════════════════
    # AI 工具（DM 调用；trpg_help 供通用 AI 回答「怎么玩」）
    # ═══════════════════════════════════════════════════════════

    @ai_tool(name="trpg_help", description="查询 TRPG 跑团的玩法与命令说明（如何开局、建卡、行动、掷骰、结束）。当用户问「跑团怎么玩」「跑团有哪些命令」时调用。")
    async def tool_trpg_help(self) -> str:
        return PLAY_GUIDE

    @ai_tool(name="dice_roll", description="掷骰检定。expression 如 'd20+3'、'3d6'、'd100'；reason 为检定说明（如 '潜行检定 DC15'）")
    async def tool_dice_roll(self, expression: str, reason: str = "") -> str:
        desc, total, rolls = parse_roll(expression)
        detail = f"（{'、'.join(str(r) for r in rolls)}）" if rolls else ""
        return f"🎲 {reason or desc}：{desc} = {total} {detail}"

    @ai_tool(name="update_scene", description="更新当前场景（地点/时间/天气/在场NPC等）")
    async def tool_update_scene(self, scene: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        await TrpgStore.update_session(session.id, current_scene=scene[:2000])
        return f"场景已更新：{scene[:200]}"

    @ai_tool(name="update_state", description="更新角色状态/世界状态。changes 为 JSON 字符串，如 '{\"hp\": 12}'")
    async def tool_update_state(self, changes: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        try:
            data = json.loads(changes) if isinstance(changes, str) else changes
        except json.JSONDecodeError:
            return "changes 不是合法 JSON"
        # HP/MP/SAN 等角色数值更新到角色卡；其余并入世界状态
        char = await TrpgStore.get_character(session.id, ctx.user_id)
        numeric = {k: int(v) for k, v in data.items() if isinstance(v, (int, float)) and k in ("hp", "hp_max", "mp", "mp_max", "san", "san_max")}
        if char is not None and numeric:
            await TrpgStore.update_character(char.id, **numeric)
        state = json.loads(session.world_state or "{}")
        changes_log: list = state.setdefault("changes", [])
        changes_log.append(data)
        del changes_log[:-30]  # 只保留最近 30 条，避免无限膨胀
        await self._save_state(session.id, state)
        return f"状态已更新：{changes[:200]}"

    @ai_tool(name="skill_check", description="技能检定。system 为规则系统(dnd5e/coc7e/custom)；target 为 DC 或 COC 技能值；modifier 为 D&D 调整值；reason 为检定说明（如 '潜行 DC15'）")
    async def tool_skill_check(self, system: str, target: int, modifier: int = 0, reason: str = "") -> str:
        res = check_skill(system, int(target), int(modifier))
        if res.get("system") == "coc7e":
            return f"🎲 {reason or '检定'}：d100 = {res['roll']} / {res['target']} → {res['level']}"
        extra = "（大成功）" if res.get("critical") else ("（大失败）" if res.get("fumble") else "")
        return f"🎲 {reason or '检定'}：d20+{int(modifier)} = {res['roll']}（自然{res['natural']}） vs DC{res['target']} → {'成功' if res['success'] else '失败'}{extra}"

    @ai_tool(name="apply_damage", description="对角色扣血/回血。target 为角色名或 '自己'；amount 为正=受伤、负=治疗；reason 为原因")
    async def tool_apply_damage(self, target: str, amount: int, reason: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        key = (target or "").strip()
        char = await TrpgStore.get_character(session.id, ctx.user_id) if key in ("自己", "self", "我", "") else None
        if char is None:
            char = await TrpgStore.get_character_by_name(session.id, key)
        if char is None:
            return f"找不到角色「{target}」，请确认其已 #建卡"
        res = apply_damage(char.hp, int(amount))
        await TrpgStore.update_character(char.id, hp=res["hp"])
        verb = "受到" if int(amount) >= 0 else "恢复"
        return f"💥 {char.name} {verb} {abs(int(amount))} 点（{reason or '—'}）：HP {char.hp} → {res['hp']}{'，倒地/濒死！' if res['down'] else ''}"

    @ai_tool(name="sanity_check", description="COC 理智检定并结算 SAN 损失。severity 取 mild/moderate/severe/extreme（轻微/中度/重度/极端）；reason 为触发原因")
    async def tool_sanity_check(self, severity: str = "mild", reason: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        char = await TrpgStore.get_character(session.id, ctx.user_id)
        loss = sanity_loss(severity)
        if char is None or not char.san_max:
            return f"🎲 理智损失（{reason or severity}）：{loss['expr']}（该玩家无 SAN 卡，请提示其 #建卡）"
        res = check_coc(char.san)
        taken = loss["success_loss"] if res["success"] else loss["fail_loss"]
        new_san = max(0, char.san - taken)
        await TrpgStore.update_character(char.id, san=new_san)
        madness = "，陷入临时疯狂！" if new_san == 0 or taken >= 5 else ""
        return f"🎲 理智检定 d100={res['roll']}/{char.san} → {res['level']}：损失 {taken}（{loss['expr']}），SAN {char.san} → {new_san}{madness}"

    @ai_tool(name="add_memory", description="记录重要剧情事实/线索/玩家发现，供后续剧情连续性参考。note 为要记住的事实，如 '玩家拿走了书房的日记'")
    async def tool_add_memory(self, note: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        state = json.loads(session.world_state or "{}")
        memories: list[str] = state.setdefault("memories", [])
        memories.append(note[:500])
        del memories[:-50]  # 只保留最近 50 条，避免 world_state 无限膨胀
        await self._save_state(session.id, state)
        return f"已记住：{note[:120]}"

    @ai_tool(name="update_npc", description="新增/更新一个 NPC 记录。name 为 NPC 名字；info 为态度/动机/秘密等描述")
    async def tool_update_npc(self, name: str, info: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        state = json.loads(session.world_state or "{}")
        npcs: dict = state.setdefault("npcs", {})
        npcs[name[:64]] = info[:500]
        await self._save_state(session.id, state)
        return f"NPC「{name}」已更新"

    @ai_tool(name="add_clue", description="记录一条玩家已发现的关键线索。clue 为线索内容")
    async def tool_add_clue(self, clue: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        state = json.loads(session.world_state or "{}")
        clues: list = state.setdefault("clues", [])
        clues.append(clue[:300])
        del clues[:-50]
        await self._save_state(session.id, state)
        return f"线索已记录：{clue[:120]}"

    @ai_tool(name="set_flag", description="设置世界旗标（如 '仪式已启动'）。key 为旗标名，value 为值（如 'true'、'已发生'）")
    async def tool_set_flag(self, key: str, value: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "无法确定会话"
        session = await TrpgStore.get_active_session(self._session_key(ctx))
        if session is None:
            return "无进行中的会话"
        state = json.loads(session.world_state or "{}")
        flags: dict = state.setdefault("flags", {})
        flags[key[:64]] = value[:200]
        await self._save_state(session.id, state)
        return f"旗标已设置：{key}={value}"

    @staticmethod
    async def _save_state(session_id: int, state: dict) -> None:
        await TrpgStore.update_session(session_id, world_state=json.dumps(state, ensure_ascii=False)[:8000])

    # ═══════════════════════════════════════════════════════════
    # 辅助
    # ═══════════════════════════════════════════════════════════

    @staticmethod
    def _build_card(system: str, name: str) -> dict[str, Any]:
        """按规则系统生成一张完整角色卡（属性 + 派生 HP/MP/SAN，COC 按官方公式）。"""
        attrs = TrpgPlugin._roll_attributes(system)
        raw = attrs.get("属性", {})
        card: dict[str, Any] = {
            "name": name,
            "system": system,
            "attributes": json.dumps(attrs, ensure_ascii=False),
            "mp": 0,
            "mp_max": 0,
            "san": 0,
            "san_max": 0,
            "skills": "{}",
            "inventory": "[]",
        }
        if system == "coc7e":
            d = coc_derived(raw)
            card.update(hp=d["hp"], hp_max=d["hp"], mp=d["mp"], mp_max=d["mp"], san=d["san"], san_max=d["san"])
        else:
            d = dnd5e_derived(raw)
            card.update(hp=d["hp"], hp_max=d["hp"])
        return card

    @staticmethod
    def _roll_attributes(system: str) -> dict[str, Any]:
        """随机生成基础属性。"""
        import random

        if system == "coc7e":
            attrs = {k: random.randint(1, 6) * 5 for k in ("力量", "体质", "体型", "敏捷", "外貌", "意志", "教育", "智力")}
            return {"属性": attrs}
        # D&D 5e：4d6k3 掷六项
        scores = {}
        for key in ("力量", "敏捷", "体质", "智力", "感知", "魅力"):
            rolls = sorted(random.randint(1, 6) for _ in range(4))
            scores[key] = sum(rolls[1:])
        return {"属性": scores}

    @staticmethod
    def _format_char(char: Any) -> str:
        if char is None:
            return "（该玩家尚未建卡）"
        parts = [f"{char.name}（{SYSTEM_NAMES.get(char.system, char.system)}）"]
        if char.hp_max:
            parts.append(f"HP {char.hp}/{char.hp_max}")
        if char.san_max:
            parts.append(f"SAN {char.san}/{char.san_max}")
        try:
            attrs = json.loads(char.attributes or "{}").get("属性", {})
            if attrs:
                parts.append("属性 " + " ".join(f"{k}{v}" for k, v in attrs.items()))
        except (json.JSONDecodeError, AttributeError):
            pass
        return " · ".join(parts)

    @staticmethod
    def _format_char_card(char: Any) -> str:
        lines = [f"📋 {char.name}（{SYSTEM_NAMES.get(char.system, char.system)}）"]
        if char.hp_max:
            lines.append(f"HP：{char.hp}/{char.hp_max}")
        if char.mp_max:
            lines.append(f"MP：{char.mp}/{char.mp_max}")
        if char.san_max:
            lines.append(f"SAN：{char.san}/{char.san_max}")
        try:
            attrs = json.loads(char.attributes or "{}").get("属性", {})
            if attrs:
                lines.append("属性：" + " ".join(f"{k} {v}" for k, v in attrs.items()))
        except (json.JSONDecodeError, AttributeError):
            pass
        try:
            skills = json.loads(char.skills or "{}")
            if skills:
                lines.append("技能：" + " ".join(f"{k} {v}" for k, v in skills.items()))
        except (json.JSONDecodeError, AttributeError):
            pass
        return "\n".join(lines)
