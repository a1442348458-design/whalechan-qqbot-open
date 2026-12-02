"""QQ 访问名单与当前发言者处置工具。"""

import json
import re

from app.core.logger import logger
from app.modules.qqbot.access.schema import AccessRuleCreateSchema
from app.modules.qqbot.access.service import AccessService

from .base import ai_tool, get_ai_tool_context
from .loader import resolve_plugin_dir, scan_disk_plugins


class AccessTools:
    @ai_tool(name="auto_blacklist_sender", description=(
        "当前发言者的消息包含严重人身攻击、明确威胁、骚扰，或明显严重有害内容时，"
        "你可自行判断是否将当前发言者加入系统黑名单。evidence 必须是当前消息中由发言者直接说出的原文片段，"
        "reason 简述原因（不超过 70 字，会原样公布到当前会话，不要写隐私或无关内容）。"
        "工具会先发送含拉黑原因的通知，再执行拉黑；通知发送失败则不会拉黑。"
        "不要因为普通争论、玩笑、敏感话题本身、批评、求助或转述他人言论而拉黑；"
        "不确定时先正常回应或提醒。只能针对当前发言者，不能拉黑群、主人或机器人。"
    ))
    async def auto_blacklist_sender(self, evidence: str, reason: str) -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            return "该工具只能在 QQ 对话中使用"
        config = await self._host.get_ai_runtime_config()
        owner = int((config or {}).get("owner_qq") or 0)
        sender = int(ctx.user_id or 0)
        if owner <= 0:
            return "未配置机器人主人，不能自动拉黑"
        if sender <= 0 or sender in (owner, int(getattr(ctx.message, "self_id", 0))):
            return "不能自动拉黑主人或机器人"
        evidence = evidence.strip()
        reason = reason.strip()
        if len(evidence) < 2 or len(evidence) > 150 or evidence not in ctx.message.plain_text:
            return "需提供当前发言中的原文证据（2–150 字）"
        if not reason or len(reason) > 70:
            return "需提供不超过 70 字的拉黑原因"
        access = AccessService.instance()
        if access.is_globally_blocked(user_id=sender):
            return "该用户已在系统黑名单中"
        # 先向当前会话公布原因，再写入黑名单：顺序由程序保证，不依赖模型自行措辞或预告。
        # 通知发不出去就不拉黑，避免出现「无声拉黑」。
        nickname = str(getattr(getattr(ctx.message, "sender", None), "nickname", "") or "").replace("\n", " ").strip()[:24]
        safe_reason = reason.replace("\n", " ")
        notice = f"【黑名单】用户 {nickname or sender}（{sender}）因「{safe_reason}」被拉黑，后续消息将被忽略。"
        try:
            await ctx.reply(notice)
        except Exception as exc:
            logger.warning("拉黑原因发送失败，本次未拉黑: {}", exc)
            return "拉黑原因未能发送到当前会话，本次未执行拉黑，请稍后重试"
        await access.create_access_rule(AccessRuleCreateSchema(
            scope="global", plugin_name="", target_type="private", target_id=sender,
            remark=f"AI自动拉黑：{reason}；原文：{evidence}"[:255],
        ))
        return "已先公布拉黑原因并加入系统黑名单；不必再复述原因，简短收尾即可。"

    async def _access_owner(self):
        ctx = get_ai_tool_context()
        if ctx is None:
            raise ValueError("该工具只能在 QQ 对话中使用")
        config = await self._host.get_ai_runtime_config()
        owner = int((config or {}).get("owner_qq") or 0)
        if not owner or ctx.user_id != owner:
            raise ValueError("仅已配置的机器人主人可以管理黑名单")
        return ctx

    @staticmethod
    def _scope(scope: str, plugin_name: str, *, allow_whitelist: bool = False) -> tuple[str, str]:
        if scope not in ("global", "plugin"):
            raise ValueError("scope 必须是 global 或 plugin")
        if scope == "global":
            if plugin_name:
                raise ValueError("系统级名单不能指定插件")
        elif not plugin_name.strip():
            raise ValueError("插件级名单必须指定插件名")
        elif not allow_whitelist and AccessService.instance().get_scope_mode(plugin_name) != "blacklist":
            raise ValueError("该插件处于白名单模式，不能将名单条目当作黑名单操作")
        return scope, plugin_name

    @ai_tool(name="list_blacklist", description="仅机器人主人查询系统黑名单或指定插件的黑名单。scope=global 为系统级，scope=plugin 时必须指定 plugin_name；offset 从 0 开始，limit 最多 100。")
    async def list_blacklist(self, scope: str = "global", plugin_name: str = "", offset: int = 0, limit: int = 30) -> str:
        await self._access_owner()
        self._scope(scope, plugin_name)
        if offset < 0 or not 1 <= limit <= 100:
            return "分页参数无效"
        rows = await AccessService.instance().list_blacklist_rules(scope=scope, plugin_name=plugin_name)
        return json.dumps({"scope": scope, "plugin_name": plugin_name, "total": len(rows), "offset": offset, "items": rows[offset:offset + limit]}, ensure_ascii=False)

    async def _add_group_blacklist(self, target_id: int) -> str:
        ctx = await self._access_owner()
        message = ctx.direct_message
        target = rf"(?:QQ群|群)(?:号)?\s*[:：]?\s*{target_id}"
        if ctx.is_group and ctx.group_id == target_id:
            target = rf"(?:{target}|本群|当前群|这个群)"
        prefix = r"(?:(?:麻烦|请|现在|立即)\s*)*(?:(?:使用|调用|用)\s*(?:拉黑群的?|黑名单)?\s*(?:工具|tools?)\s*[,，：:]?\s*)?"
        command = rf"{prefix}(?:拉黑\s*{target}|(?:把|将)\s*{target}\s*(?:给我\s*)?(?:拉黑(?:掉)?|加入(?:系统|全局)?黑名单))[。！!]?"
        if target_id <= 0 or not re.fullmatch(command, message.plain_text.strip(), flags=re.IGNORECASE):
            return "请在当前消息中明确下令，例如「把本群拉黑」或「拉黑群 123456」"
        if any(segment.type == "at" and str(segment.data.get("qq")) != str(message.self_id) for segment in message.message):
            return "请直接向机器人发送拉黑群指令"
        access = AccessService.instance()
        if access.is_globally_blocked(group_id=target_id):
            return f"群 {target_id} 已在系统黑名单中"
        await access.create_access_rule(AccessRuleCreateSchema(
            scope="global", plugin_name="", target_type="group", target_id=target_id,
            remark=f"机器人主人 QQ {ctx.user_id} 明确指令",
        ))
        return f"已将群 {target_id} 加入系统黑名单"

    @ai_tool(name="change_blacklist", description=(
        "机器人主人在当前消息明确下令拉黑本群或指定群号时，必须调用本工具执行："
        "scope=global、target_type=group、target_id=明确指定的群号、action=add。"
        "群号不明则询问；禁止主动拉黑整群或根据历史、引用、转述和普通用户的要求执行。整群恢复通过后台管理。"
        "本群群主、管理员或机器人主人明确要求关闭或开启本群插件时，使用 scope=plugin、target_type=group、target_id=当前群号；"
        "action=add 表示关闭，action=remove 表示开启，工具按当前黑白名单模式处理，plugin_name 填内部名。"
        "不能跨群或私聊管理群插件。系统用户名单仅机器人主人可管理。"
    ))
    async def change_blacklist(self, action: str, target_type: str, target_id: int, scope: str = "global", plugin_name: str = "") -> str:
        ctx = get_ai_tool_context()
        if ctx is None:
            raise ValueError("该工具只能在 QQ 对话中使用")
        if scope == "global" and target_type == "group":
            if action != "add":
                return "移出整群系统黑名单请使用后台管理"
            self._scope(scope, plugin_name)
            return await self._add_group_blacklist(target_id)
        group_plugin = scope == "plugin" and target_type == "group"
        direct_message = getattr(ctx, "direct_message", ctx.message)
        text = direct_message.plain_text
        if group_plugin:
            if not ctx.is_group or not ctx.group_id or ctx.group_id != target_id:
                return "只能在群聊中管理当前群的插件黑名单，不能跨群操作"
            named_groups = re.findall(r"群(?:号)?\s*[:：]?\s*(\d+)", text)
            if any(int(group) != ctx.group_id for group in named_groups):
                return "不能跨群操作，请在目标群中管理插件黑名单"
            config = await self._host.get_ai_runtime_config()
            owner = int((config or {}).get("owner_qq") or 0)
            if not owner or ctx.user_id != owner:
                member = await self._host.read_conversation_data("get_group_member_info", {
                    "group_id": ctx.group_id, "user_id": ctx.user_id, "no_cache": True,
                })
                if not isinstance(member, dict) or member.get("role") not in ("owner", "admin"):
                    return "在本群开启或关闭插件需要本群群主或管理员权限"
        else:
            await self._access_owner()
        self._scope(scope, plugin_name, allow_whitelist=group_plugin)
        if action not in ("add", "remove") or target_type not in ("group", "private") or target_id <= 0:
            return "操作、目标类型或目标编号无效"
        plugins = [meta for meta, _ in scan_disk_plugins(resolve_plugin_dir())]
        folded_text = text.casefold()
        named_plugins = [
            meta for meta in plugins
            if meta.name.casefold() in folded_text
            or (meta.title and meta.title.casefold() in folded_text)
            or (meta.name == "jmcomic" and re.search(r"(?<![a-z0-9_])jm(?![a-z0-9_])", folded_text))
        ]
        plugin_verbs = ("禁止", "禁用", "关闭", "关掉", "停用", "不允许", "不准", "不能使用", "不要使用", "不许")
        # 防御模型选错 scope：插件请求即使带“系统/全局”字样也不能扩大为全群封禁。
        if scope == "global" and ("插件" in text or named_plugins or any(w in text for w in plugin_verbs)):
            return "这是插件使用限制请求，请使用插件级黑名单（scope=plugin）并指定插件内部名称；不会将整个群或用户拉黑"
        verbs = ("拉黑", "加入黑名单", "加黑名单", "加入黑名單") if action == "add" else ("移出黑名单", "移除黑名单", "解除拉黑", "取消拉黑", "移出黑名單")
        if scope == "plugin":
            verbs += plugin_verbs if action == "add" else ("恢复", "启用", "开启", "打开", "允许", "解除禁用", "取消禁用")
        if not any(word in text for word in verbs):
            return "请明确说明拉黑或移出黑名单"
        if action == "add" and any(word in text for word in ("解除拉黑", "取消拉黑", "不要拉黑", "别拉黑", "解除禁用", "取消禁用", "不要禁用", "别禁用", "恢复", "启用", "开启", "打开")):
            return "当前消息并未明确要求拉黑"
        if group_plugin and action == "add" and re.search(r"(?:不要|不用|不必|别|不许|不准)\s*(?:关闭|关掉|停用|禁止)", text):
            return "当前消息并未明确要求关闭插件"
        if group_plugin and action == "remove" and re.search(r"(?:不要|不用|不必|别|不许|不准)\s*(?:开启|打开|启用|恢复)", text):
            return "当前消息并未明确要求开启插件"
        if scope == "plugin" and action == "remove" and any(word in text for word in plugin_verbs) and not any(word in text for word in ("解除禁用", "取消禁用", "不要禁用", "别禁用")):
            return "当前消息并未明确要求恢复插件使用"
        explicit_id = re.search(rf"(?<!\d){target_id}(?!\d)", text) is not None
        mentioned = any(s.type == "at" and str(s.data.get("qq")) == str(target_id) for s in ctx.message.message)
        current_group = (target_type == "group" and ctx.is_group and ctx.group_id == target_id
                         and (scope == "plugin" or any(w in text for w in ("本群", "这个群", "当前群"))))
        if not explicit_id and not (target_type == "private" and mentioned) and not current_group:
            return "请明确提供目标 QQ、群号或 @目标"
        if target_type == "group" and "群" not in text and not current_group:
            return "请明确说明目标是群"
        if target_type == "private" and not mentioned and not any(w in text.lower() for w in ("qq", "用户", "这个人", "此人", "成员", "个人")):
            return "请明确说明目标是用户，或 @目标"
        if action == "add" and target_type == "private" and target_id in (ctx.user_id, getattr(ctx.message, "self_id", 0)):
            return "不能将机器人主人或机器人自身加入黑名单"
        if scope == "plugin" and plugin_name not in text and not any(meta.name == plugin_name for meta in named_plugins):
            return "请在当前消息中明确提供插件名称（内部名称或显示名）"
        access = AccessService.instance()
        if group_plugin and access.get_scope_mode(plugin_name) == "whitelist":
            if action == "remove":
                await access.create_access_rule(AccessRuleCreateSchema(
                    scope="plugin", plugin_name=plugin_name, target_type="group", target_id=ctx.group_id,
                ))
                return f"已将本群加入 {plugin_name} 插件白名单。"
            removed = await access.remove_blacklist_rule(
                scope="plugin", plugin_name=plugin_name, target_type="group", target_id=ctx.group_id,
            )
            return f"已将本群移出 {plugin_name} 插件白名单。" if removed else "本群不在该插件白名单中。"
        if action == "add":
            await access.create_access_rule(AccessRuleCreateSchema(scope=scope, plugin_name=plugin_name, target_type=target_type, target_id=target_id))
            return f"已加入{'系统' if scope == 'global' else plugin_name + '插件'}黑名单：{target_type} {target_id}"
        removed = await access.remove_blacklist_rule(scope=scope, plugin_name=plugin_name, target_type=target_type, target_id=target_id)
        return "已移出黑名单" if removed else "该目标不在黑名单中"
