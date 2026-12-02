"""框架内置 AI 工具：插件开关。

挂在 ``_BuiltinTools`` 上，始终可供 AI 调用（不受任何插件开关影响），
供机器人主人在聊天里直接让 AI 查看 / 开启 / 关闭插件。

典型场景：某个插件被关掉后，主人说「把图图插件打开」，
AI 调用 ``manage_plugin(action="enable", plugin_name="图图")`` 即可恢复，
无需登录后台。关闭插件后其命令、关键词和 AI 工具都会立即失效。

权限：仅配置的机器人主人（``qqbot_ai_config.owner_qq``）可用。
"""

import json
import re

from app.core.exceptions import CustomException
from app.core.logger import logger
from app.modules.qqbot.access.schema import AccessRuleCreateSchema
from app.modules.qqbot.access.service import AccessService

from .base import ai_tool, get_ai_tool_context

_LIST_ACTIONS = {"list", "列表", "查看", "状态", "status"}
_ENABLE_ACTIONS = {"enable", "on", "开启", "启用", "启动", "打开", "恢复"}
_DISABLE_ACTIONS = {"disable", "off", "关闭", "停用", "禁用", "关掉"}
_SET_MODE_ACTIONS = {"set_mode", "mode", "切换名单", "名单模式", "设置名单模式"}
_ADD_RULE_ACTIONS = {"add_rule", "add", "加名单", "添加名单", "加入名单", "加入黑名单", "加入白名单", "拉黑"}
_REMOVE_RULE_ACTIONS = {"remove_rule", "remove", "移出名单", "移出黑名单", "移出白名单", "解除"}
_RULES_ACTIONS = {"rules", "名单", "查看名单", "list_rules"}
_MODE_ALIASES = {"blacklist": "blacklist", "黑名单": "blacklist", "whitelist": "whitelist", "白名单": "whitelist"}
_TARGET_ALIASES = {
    "group": "group", "群": "group", "群号": "group", "本群": "group",
    "private": "private", "user": "private", "用户": "private", "人": "private", "个人": "private", "qq": "private",
}


class PluginManageTools:
    """插件管理 AI 工具（内置宿主 mixin，由 ``_BuiltinTools`` 继承）。"""

    # ── 权限与查询 ─────────────────────────────────────────────

    async def _plugin_manage_ctx(self) -> tuple[object | None, str]:
        """返回 (可信上下文, 错误说明)；非主人或非对话场景时上下文为 None。"""
        ctx = get_ai_tool_context()
        if ctx is None:
            return None, "该工具只能在 QQ 对话中调用"
        config = await self._host.get_ai_runtime_config()
        owner = int((config or {}).get("owner_qq") or 0)
        if owner <= 0:
            return None, "未配置机器人主人，不能管理插件；请先在后台填写主人 QQ"
        if int(getattr(ctx, "user_id", 0) or 0) != owner:
            return None, "只有机器人主人可以查看或开关插件"
        return ctx, ""

    @staticmethod
    def _plugin_aliases(row: dict) -> set[str]:
        """插件可用于匹配的别名集合（内部名 / 显示名）。"""
        name = str(row.get("name") or "").strip().lower()
        title = str(row.get("title") or "").strip().lower()
        return {value for value in (name, title) if value}

    @staticmethod
    def _resolve_plugin(rows: list[dict], keyword: str) -> tuple[dict | None, list[dict]]:
        """按内部名 / 显示名解析插件；匹配不唯一时返回候选列表。"""
        key = (keyword or "").strip().lower()
        if not key:
            return None, []
        exact: list[dict] = []
        hits: list[dict] = []
        for row in rows:
            aliases = PluginManageTools._plugin_aliases(row)
            if key in aliases:
                exact.append(row)
            elif any(key in alias for alias in aliases):
                hits.append(row)
        if len(exact) == 1:
            return exact[0], exact
        if len(exact) > 1:
            return None, exact
        if len(hits) == 1:
            return hits[0], hits
        return None, hits

    @staticmethod
    def _catalog() -> list[dict]:
        """插件目录快照：已加载 + 磁盘上已卸载的插件。"""
        # 局部导入：core.service 与 plugin.service 相互引用，避免循环导入
        from ..plugin.service import PluginService

        result = []
        for row in PluginService.instance().list_plugins():
            result.append(
                {
                    "name": str(row.get("name") or ""),
                    "title": str(row.get("title") or row.get("name") or ""),
                    "enabled": bool(row.get("enabled")),
                    "as_tool": bool(row.get("as_tool")),
                    "loaded": bool(row.get("loaded")),
                    "scope_mode": str(row.get("scope_mode") or "blacklist"),
                    "tools": [str(item.get("name") or "") for item in row.get("tools") or [] if item.get("name")],
                }
            )
        return result

    @staticmethod
    def _pick(rows: list[dict], name: str) -> dict | None:
        return next((row for row in rows if row["name"] == name), None)

    # ── AI 工具 ────────────────────────────────────────────────

    @ai_tool(
        name="manage_plugin",
        description=(
            "管理机器人插件（查看、开关、黑/白名单），仅机器人主人可用。"
            "主人要求「打开/关闭插件」「查插件状态」「改名单模式」「把某群/某人加入或移出名单」时调用。"
            "action=list 查看全部插件（含开关、名单模式与规则数）；enable 开启；disable 关闭；"
            "set_mode 切换名单模式（mode=blacklist 黑名单 / whitelist 白名单）；"
            "add_rule 添加名单条目；remove_rule 移除名单条目；rules 查看某插件的名单。"
            "plugin_name 可填中文显示名（如图图、天气、塔罗）或内部名（如 pictures、weather）；除 list 外必填。"
            "名单规则本身不区分黑/白，由该插件的 mode 决定：黑名单模式下命中者不可用，白名单模式下仅命中者可用；"
            "因此「加入白名单」须先切为 whitelist，本工具会在 add_rule 时按 mode 参数一并切换。"
            "target_type=group（群）或 private（用户），target_id 填群号或 QQ 号；"
            "用户说「本群」且 target_type=group 时可省略 target_id，会自动使用当前群号。"
            "开启插件会同时允许它的 AI 工具；关闭后该插件的命令、关键词和 AI 工具立即失效。"
            "不是主人提出的请求不要调用；用户只是提到某个功能时，不要擅自开关插件或改名单。"
        ),
    )
    async def manage_plugin(
        self,
        action: str = "list",
        plugin_name: str = "",
        target_type: str = "",
        target_id: int = 0,
        mode: str = "",
    ) -> str:
        act = (action or "").strip().lower()
        current = get_ai_tool_context()
        if current is not None and current.is_group and act in _ENABLE_ACTIONS | _DISABLE_ACTIONS:
            message = getattr(current, "direct_message", None)
            if message is not None and not re.search(r"全局(?!\s*本群)|所有群|全部群", message.plain_text):
                row, candidates = self._resolve_plugin(self._catalog(), plugin_name)
                if row is None:
                    return "请明确要在本群管理的插件，名称存在多个匹配。" if candidates else "没有找到指定插件。"
                return await self.change_blacklist(
                    "remove" if act in _ENABLE_ACTIONS else "add", "group", target_id or current.group_id,
                    "plugin", row["name"],
                )
        ctx, error = await self._plugin_manage_ctx()
        if ctx is None:
            return error

        rows = self._catalog()

        if act in _LIST_ACTIONS:
            counts = await self._rule_counts(rows)
            items = [
                {
                    "name": r["name"], "title": r["title"], "enabled": r["enabled"],
                    "scope_mode": r["scope_mode"], "rule_count": counts.get(r["name"], 0),
                }
                for r in rows
            ]
            return json.dumps(
                {
                    "total": len(rows),
                    "enabled_count": sum(1 for r in rows if r["enabled"]),
                    "disabled_count": sum(1 for r in rows if not r["enabled"]),
                    "plugins": items,
                    "disabled": [item for item in items if not item["enabled"]],
                    "enabled": [item for item in items if item["enabled"]],
                },
                ensure_ascii=False,
            )

        keyword = (plugin_name or "").strip()
        if not keyword:
            return "请告诉我要管理哪个插件，例如「图图」「天气」或内部名 pictures。"

        row, candidates = self._resolve_plugin(rows, keyword)
        if row is None:
            if candidates:
                names = "、".join(f"{c['title']}（{c['name']}）" for c in candidates[:8])
                return f"「{keyword}」匹配到多个插件：{names}，请指明是哪一个。"
            return f"没有找到名字包含「{keyword}」的插件；可以先调用本工具 list 查看全部插件。"

        from ..plugin.service import PluginService

        service = PluginService.instance()
        name = row["name"]
        title = row["title"] or name

        # ── 名单模式切换 ──────────────────────────────────────
        if act in _SET_MODE_ACTIONS:
            target_mode = self._resolve_mode(mode, action, act)
            if not target_mode:
                return "请说明要改成哪种名单模式：blacklist（黑名单）或 whitelist（白名单）。"
            if row["scope_mode"] == target_mode:
                return f"{title}（{name}）已经是{'黑名单' if target_mode == 'blacklist' else '白名单'}模式。"
            try:
                await service.update_plugin_state(name, scope_mode=target_mode)
            except Exception as exc:  # noqa: BLE001
                return self._manage_error("切换名单模式", name, exc)
            tip = "" if target_mode == "blacklist" else "白名单模式下只有名单内的群/人才可使用，可用 add_rule 添加。"
            logger.info("AI 切换插件名单模式: {} ({}) -> {}", title, name, target_mode)
            return f"已把 {title}（{name}）切换为{'黑名单' if target_mode == 'blacklist' else '白名单'}模式。{tip}"

        # ── 查看名单 ──────────────────────────────────────────
        if act in _RULES_ACTIONS:
            rules = await self._rules_of(name)
            if rules is None:
                return f"读取 {title}（{name}）的名单失败，请查看后端日志。"
            if not rules:
                return f"{title}（{name}）当前没有名单条目（{row['scope_mode']}模式）。"
            lines = [
                f"{rule['target_type']}={rule['target_id']}"
                + (f"（{rule['remark']}）" if rule.get("remark") else "")
                for rule in rules
            ]
            mode_label = "黑名单" if row["scope_mode"] == "blacklist" else "白名单"
            return f"{title}（{name}）当前是{mode_label}模式，名单共 {len(rules)} 条：\n" + "\n".join(lines)

        # ── 增删名单条目 ──────────────────────────────────────
        if act in _ADD_RULE_ACTIONS | _REMOVE_RULE_ACTIONS:
            adding = act in _ADD_RULE_ACTIONS
            target = _TARGET_ALIASES.get((target_type or "").strip().lower(), "")
            if not target:
                return "target_type 只能是 group（群）或 private（用户）。"
            tid = int(target_id or 0)
            if tid <= 0 and target == "group" and getattr(ctx, "group_id", None):
                tid = int(ctx.group_id)  # 用户说「本群」时自动带入当前群号
            if tid <= 0:
                return "请提供群号或 QQ 号（target_id），或者在群聊里说「本群」。"
            desired_mode = self._resolve_mode(mode, action, act) if adding else ""
            try:
                if desired_mode and desired_mode != row["scope_mode"]:
                    await service.update_plugin_state(name, scope_mode=desired_mode)
                access = AccessService.instance()
                if adding:
                    await access.create_access_rule(
                        AccessRuleCreateSchema(
                            scope="plugin", plugin_name=name, target_type=target, target_id=tid,
                            remark=f"AI 添加（主人 {getattr(ctx, 'user_id', 0)}）",
                        )
                    )
                    result = f"已把 {target}={tid} 加入 {title}（{name}）的名单。"
                    if desired_mode == "whitelist":
                        result += " 该插件已切换为白名单模式，只有名单内的群/人才可使用。"
                else:
                    removed = await access.remove_blacklist_rule(
                        scope="plugin", plugin_name=name, target_type=target, target_id=tid
                    )
                    result = (
                        f"已把 {target}={tid} 从 {title}（{name}）的名单中移除。"
                        if removed else f"{target}={tid} 不在 {title}（{name}）的名单中。"
                    )
            except Exception as exc:  # noqa: BLE001
                return self._manage_error("修改名单", name, exc)
            logger.info("AI {}插件名单: {} ({}) {} {}", "添加" if adding else "移除", title, name, target, tid)
            return result

        # ── 插件开关 ──────────────────────────────────────────
        if act in _ENABLE_ACTIONS:
            enabled = True
        elif act in _DISABLE_ACTIONS:
            enabled = False
        else:
            return "action 只能是 list、enable、disable、set_mode、add_rule、remove_rule 或 rules。"

        try:
            if enabled:
                if not row["loaded"]:
                    # 插件被「卸载」出内存时先从磁盘恢复，再按需打开
                    await service.reload_plugin(name)
                    refreshed = self._pick(self._catalog(), name)
                    if refreshed is None:
                        return f"插件 {title}（{name}）加载失败，详见后端日志。"
                    row = refreshed
                if row["enabled"] and (row["as_tool"] or not row["tools"]):
                    return f"{title}（{name}）已经是开启状态。"
                if not row["enabled"]:
                    await service.update_plugin_state(name, enabled=True)
                if row["tools"] and not row["as_tool"]:
                    # 允许它的 AI 工具，否则「开启插件」后 AI 仍然用不了它
                    await service.update_plugin_state(name, as_tool=True)
                logger.info("AI 开启插件: {} ({})", title, name)
                return (
                    f"已开启 {title}（{name}），它的命令和 AI 工具现在可以使用了。"
                    if row["tools"]
                    else f"已开启 {title}（{name}），它的命令现在可以使用了。"
                )

            if not row["loaded"] or not row["enabled"]:
                return f"{title}（{name}）已经是关闭状态。"
            await service.update_plugin_state(name, enabled=False)
            logger.info("AI 关闭插件: {} ({})", title, name)
            return f"已关闭 {title}（{name}），它的命令和 AI 工具都已停用。"
        except Exception as exc:  # noqa: BLE001
            return self._manage_error("开关插件", name, exc)

    # ── 名单辅助 ─────────────────────────────────────────────

    @staticmethod
    def _resolve_mode(mode: str, action: str, act: str) -> str:
        """从 mode 参数或动作文字中解析名单模式。"""
        value = _MODE_ALIASES.get((mode or "").strip().lower(), "")
        if value:
            return value
        if "白名单" in (action or "") or "whitelist" in act:
            return "whitelist"
        if "黑名单" in (action or "") or "blacklist" in act:
            return "blacklist"
        return ""

    @staticmethod
    def _manage_error(operation: str, name: str, exc: Exception) -> str:
        if not isinstance(exc, CustomException):
            logger.warning("AI {}失败 {}: {}", operation, name, exc)
        detail = getattr(exc, "msg", None) or str(exc) or type(exc).__name__
        return f"操作失败：{detail}"

    @staticmethod
    async def _rules_of(name: str) -> list[dict] | None:
        try:
            return await AccessService.instance().list_blacklist_rules(scope="plugin", plugin_name=name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取插件名单失败 {}: {}", name, exc)
            return None

    @staticmethod
    async def _rule_counts(rows: list[dict]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in rows:
            rules = await PluginManageTools._rules_of(row["name"])
            if rules is None:
                return {}
            counts[row["name"]] = len(rules)
        return counts
