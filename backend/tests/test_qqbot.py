"""QQ 机器人插件系统测试：装饰器 / 加载器（热加载、卸载、状态开关）/ 命令解析 / 访问名单。"""

import sys
from pathlib import Path

import pytest

from app.modules.message.websocket.message import GroupMessage, Sender
from app.modules.qqbot.access.service import AccessService
from app.modules.qqbot.bot.service import BotService
from app.modules.qqbot.core.base import (
    CommandContext,
    PluginContext,
    PluginMeta,
    QQPlugin,
    ai_tool,
    collect_ai_tool_methods,
    collect_command_methods,
    command,
)
from app.modules.qqbot.core.loader import PluginManager
from app.modules.qqbot.core.service import QqBotService
from app.modules.qqbot.plugin.service import PluginService
from app.modules.qqbot.subscription.service import SubscriptionService


class _FakeHost:
    """测试用宿主：记录发出的消息"""

    def __init__(self) -> None:
        self.sent: list[tuple] = []

    async def send_text(self, text: str, *, group_id=None, user_id=None, reply_to=None):
        self.sent.append(("text", text, group_id, user_id, reply_to))

    async def send_segments(self, segments, *, group_id=None, user_id=None):
        self.sent.append(("segments", segments, group_id, user_id))


def _make_message() -> GroupMessage:
    return GroupMessage(
        message_id=10,
        time=0,
        user_id=1,
        self_id=2,
        raw_message="",
        message=[],
        sender=Sender(user_id=1, nickname="测试者"),
        group_id=100,
        group_name="测试群",
    )


_PLUGIN_CODE = '''
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command


class HelloPlugin(QQPlugin):
    async def on_load(self):
        self.loaded = True

    @command("你好", help="打招呼")
    async def hello(self, ctx: CommandContext) -> str:
        return f"你好，{ctx.args_text or '朋友'}"

    @ai_tool(description="向某人问好")
    async def greet(self, name: str) -> str:
        return f"hi {name}"
'''


def _make_plugin_dir(tmp_path: Path, name: str = "hello", code: str = _PLUGIN_CODE, command_name: str = "你好") -> Path:
    """创建一个临时插件目录"""
    plugin_dir = tmp_path / name
    plugin_dir.mkdir(parents=True, exist_ok=True)
    (plugin_dir / "plugin.toml").write_text(
        f'name = "{name}"\ntitle = "T{name}"\nversion = "1.0.0"\ndescription = "测试插件"\nenabled = true\nas_tool = true\n',
        encoding="utf-8",
    )
    (plugin_dir / "plugin.py").write_text(code.replace('"你好"', f'"{command_name}"'), encoding="utf-8")
    return plugin_dir


# ================================================= #
# ******************* 装饰器 *********************** #
# ================================================= #


class TestDecorators:
    def test_command_marks_function(self) -> None:
        @command("测试", help="帮助", usage="用法")
        def func(self, ctx): ...

        spec = func.__qq_command__
        assert spec.name == "测试"
        assert spec.help == "帮助"
        assert spec.usage == "用法"

    def test_ai_tool_marks_function(self) -> None:
        @ai_tool(description="描述")
        def func(self, x: str): ...

        spec = func.__qq_ai_tool__
        assert spec.name == "func"  # 默认取方法名
        assert spec.description == "描述"

    def test_collect_from_instance(self, tmp_path: Path) -> None:
        class Demo(QQPlugin):
            @command("演示")
            async def demo(self, ctx): ...

            @ai_tool(description="x")
            async def tool_x(self, a: str) -> str: ...

        instance = Demo(PluginMeta(name="demo"), PluginContext(host=_FakeHost(), plugin_dir=tmp_path, plugin_name="demo"))
        assert list(collect_command_methods(instance)) == ["演示"]
        assert list(collect_ai_tool_methods(instance)) == ["tool_x"]


# ================================================= #
# ******************* 加载器 *********************** #
# ================================================= #


class TestPluginManager:
    async def test_load_and_command_route(self, tmp_path: Path) -> None:
        _make_plugin_dir(tmp_path)
        host = _FakeHost()
        manager = PluginManager(tmp_path, host=host)
        names = await manager.load_all()
        assert names == ["hello"]

        plugin = manager.get("hello")
        assert plugin is not None
        assert plugin.enabled and plugin.as_tool
        assert plugin.instance.loaded is True  # 生命周期 on_load 已执行

        found = manager.find_command("你好")
        assert found is not None
        _, handler = found
        ctx = CommandContext(host=host, message=_make_message(), command="你好", args=["测试者"], args_text="测试者", plugin_name="hello")
        result = await handler(ctx)
        assert result == "你好，测试者"

    async def test_state_toggle_affects_command_and_tools(self, tmp_path: Path) -> None:
        _make_plugin_dir(tmp_path)
        manager = PluginManager(tmp_path, host=_FakeHost())
        await manager.load_all()

        # 停用插件：命令不可用、工具不收集
        manager.set_enabled("hello", False)
        assert manager.find_command("你好") is None
        assert manager.collect_enabled_tools() == []

        # 重新启用但禁止作为工具
        manager.set_enabled("hello", True)
        manager.set_as_tool("hello", False)
        assert manager.find_command("你好") is not None
        assert manager.collect_enabled_tools() == []

        # 恢复
        manager.set_as_tool("hello", True)
        tools = manager.collect_enabled_tools()
        assert len(tools) == 1
        assert tools[0][1] == "greet"

    async def test_custom_state_provider(self, tmp_path: Path) -> None:
        """持久化状态优先于 plugin.toml 默认值"""
        _make_plugin_dir(tmp_path)
        manager = PluginManager(tmp_path, host=_FakeHost())
        await manager.load_all(state_provider=lambda name: (False, False))
        plugin = manager.get("hello")
        assert plugin is not None and plugin.enabled is False and plugin.as_tool is False

    async def test_unload(self, tmp_path: Path) -> None:
        _make_plugin_dir(tmp_path)
        manager = PluginManager(tmp_path, host=_FakeHost())
        await manager.load_all()
        assert await manager.unload_plugin("hello") is True
        assert manager.get("hello") is None
        assert manager.find_command("你好") is None

    async def test_reload_picks_new_code(self, tmp_path: Path) -> None:
        """热重载：修改 plugin.py 后新代码立即生效"""
        plugin_dir = _make_plugin_dir(tmp_path)
        manager = PluginManager(tmp_path, host=_FakeHost())
        await manager.load_all()
        assert manager.find_command("你好") is not None

        # 修改插件代码：把命令改为「再见」
        new_code = _PLUGIN_CODE.replace('@command("你好", help="打招呼")', '@command("再见", help="告别")')
        (plugin_dir / "plugin.py").write_text(new_code, encoding="utf-8")

        assert await manager.reload_plugin("hello") is True
        assert manager.find_command("你好") is None
        assert manager.find_command("再见") is not None

    async def test_command_conflict_keeps_first(self, tmp_path: Path) -> None:
        """命令冲突：保留先注册者，后者该命令被跳过（插件本身仍加载）"""
        _make_plugin_dir(tmp_path, name="alpha", command_name="同款")
        _make_plugin_dir(tmp_path, name="beta", command_name="同款")
        manager = PluginManager(tmp_path, host=_FakeHost())
        names = await manager.load_all()
        assert sorted(names) == ["alpha", "beta"]

        found = manager.find_command("同款")
        assert found is not None
        assert found[0].meta.name == "alpha"  # 先加载者保留
        beta = manager.get("beta")
        assert beta is not None and beta.commands == {}  # beta 的冲突命令被跳过

    async def test_duplicate_plugin_name_skipped(self, tmp_path: Path) -> None:
        """插件名冲突：两个目录声明同名插件时，后者被跳过"""
        _make_plugin_dir(tmp_path, name="dir_a")
        _make_plugin_dir(tmp_path, name="dir_b")
        # 两者 toml 的 name 都是目录名（dir_a/dir_b），改成同名模拟冲突
        (tmp_path / "dir_b" / "plugin.toml").write_text('name = "dir_a"\n', encoding="utf-8")
        manager = PluginManager(tmp_path, host=_FakeHost())
        names = await manager.load_all()
        assert names == ["dir_a"]
        assert len(manager.list_plugins()) == 1

    async def test_multi_file_plugin_relative_import(self, tmp_path: Path) -> None:
        """包式插件：plugin.py 可用相对导入引用同目录辅助模块，卸载时子模块一并清理。"""
        code = (
            "from app.modules.qqbot.core.base import CommandContext, QQPlugin, command\n"
            "from .helper import greet\n"
            "\n"
            "\n"
            "class MultiPlugin(QQPlugin):\n"
            '    @command("多文件", help="多文件插件")\n'
            "    async def multi(self, ctx: CommandContext) -> str:\n"
            "        return greet(ctx.args_text)\n"
        )
        plugin_dir = _make_plugin_dir(tmp_path, name="multi", code=code)
        (plugin_dir / "helper.py").write_text(
            'def greet(name: str) -> str:\n    return "hi " + (name or "world")\n',
            encoding="utf-8",
        )
        manager = PluginManager(tmp_path, host=_FakeHost())
        names = await manager.load_all()
        assert names == ["multi"]

        loaded = manager.get("multi")
        assert loaded is not None
        assert any(m == f"{loaded.module_name}.helper" for m in sys.modules)  # 子模块已加载

        found = manager.find_command("多文件")
        assert found is not None
        ctx = CommandContext(
            host=_FakeHost(), message=_make_message(), command="多文件", args=["AA"], args_text="AA", plugin_name="multi"
        )
        assert await found[1](ctx) == "hi AA"

        # 卸载后子模块命名空间被清理（热重载不留旧引用）
        assert await manager.unload_plugin("multi") is True
        assert not any(m == loaded.module_name or m.startswith(f"{loaded.module_name}.") for m in sys.modules)

    async def test_reload_all_report(self, tmp_path: Path) -> None:
        _make_plugin_dir(tmp_path)
        manager = PluginManager(tmp_path, host=_FakeHost())
        await manager.load_all()
        report = await manager.reload_all()
        assert report["unloaded"] == ["hello"]
        assert report["loaded"] == ["hello"]
        assert report["total"] == 1


# ================================================= #
# ******************* 命令解析 ********************* #
# ================================================= #


class TestCommandParse:
    def test_parse_basic(self) -> None:
        assert QqBotService._parse_command("#天气 北京") == ("天气", ["北京"], "北京")

    def test_parse_multi_args(self) -> None:
        assert QqBotService._parse_command("#命令 a  b c") == ("命令", ["a", "b", "c"], "a  b c")

    def test_parse_empty(self) -> None:
        assert QqBotService._parse_command("#") is None
        assert QqBotService._parse_command("# ") is None

    def test_parse_non_command(self) -> None:
        assert QqBotService._parse_command("普通文本") is None

    def test_mask_key(self) -> None:
        assert BotService._mask_key("") == ""
        assert BotService._mask_key("short") == "****"
        assert BotService._mask_key("sk-1234567890abcdef") == "sk-****cdef"


# ================================================= #
# ******************* 订阅时间解析 ***************** #
# ================================================= #


class TestSubscriptionSchedule:
    """订阅插件的时间表达解析与调度判定"""

    def test_parse_daily_time(self) -> None:
        from qq_plugins.subscription.plugin import parse_schedule

        assert parse_schedule("每天08:00") == ("0 8 * * *", "每天 08:00")
        assert parse_schedule("每天8点") == ("0 8 * * *", "每天 08:00")
        assert parse_schedule("每天8点30分") == ("30 8 * * *", "每天 08:30")
        assert parse_schedule("每天20:30") == ("30 20 * * *", "每天 20:30")

    def test_parse_weekly(self) -> None:
        from qq_plugins.subscription.plugin import parse_schedule

        assert parse_schedule("每周一09:30") == ("30 9 * * 1", "每周一 09:30")
        assert parse_schedule("每周日10点") == ("0 10 * * 7", "每周日 10:00")

    def test_parse_hourly_and_cron(self) -> None:
        from qq_plugins.subscription.plugin import parse_schedule

        assert parse_schedule("每小时") == ("0 * * * *", "每小时整点")
        assert parse_schedule("0 9 * * 1-5") == ("0 9 * * 1-5", "cron: 0 9 * * 1-5")

    def test_parse_invalid(self) -> None:
        from qq_plugins.subscription.plugin import parse_schedule

        assert parse_schedule("随便说说") is None
        assert parse_schedule("每天25点") is None
        assert parse_schedule("") is None

    def test_is_due(self) -> None:
        from datetime import datetime

        from qq_plugins.subscription.plugin import SubscriptionPlugin

        now = datetime(2026, 10, 10, 8, 0)
        assert SubscriptionPlugin._is_due("0 8 * * *", now, None) is True
        assert SubscriptionPlugin._is_due("0 8 * * *", now, now) is False  # 本分钟已执行过
        assert SubscriptionPlugin._is_due("0 9 * * *", now, None) is False
        assert SubscriptionPlugin._is_due("bad-cron", now, None) is False


# ================================================= #
# ************* HTTP 管理接口（TestClient） ********* #
# ================================================= #


class TestQqBotApi:
    """QQ 机器人管理接口：权限与基础行为"""

    def test_status_requires_auth(self, test_client) -> None:
        response = test_client.get("/qqbot/status")
        assert response.status_code in (401, 403)

    def test_status_ok(self, test_client, auth_headers) -> None:
        response = test_client.get("/qqbot/status", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert "plugin_dir" in body["data"]

    def test_plugin_list(self, test_client, auth_headers) -> None:
        response = test_client.get("/qqbot/plugin/list", headers=auth_headers)
        assert response.status_code == 200
        assert isinstance(response.json()["data"], list)

    def test_ai_config_roundtrip(self, test_client, auth_headers) -> None:
        """保存 AI 配置后读取：令牌应脱敏、字段完整"""
        response = test_client.put(
            "/qqbot/ai/config",
            headers=auth_headers,
            json={
                "enabled": True,
                "model": "test-model",
                "base_url": "https://example.com/v1",
                "api_key": "sk-test-1234567890abcdef",
                "temperature": 0.5,
                "system_prompt": "测试人设",
            },
        )
        assert response.status_code == 200

        response = test_client.get("/qqbot/ai/config", headers=auth_headers)
        data = response.json()["data"]
        assert data["model"] == "test-model"
        assert data["base_url"] == "https://example.com/v1"
        assert data["system_prompt"] == "测试人设"
        assert data["configured"] is True
        assert "sk-test-1234567890abcdef" not in data["api_key"]  # 明文不出现在响应中
        assert "****" in data["api_key"]  # 脱敏展示

    def test_subscription_list(self, test_client, auth_headers) -> None:
        response = test_client.get("/qqbot/subscription/list", headers=auth_headers)
        assert response.status_code == 200
        body = response.json()
        assert body["success"] is True
        assert "total" in body["data"]

    def test_subscription_overview_groups_reports_before_pagination(self, test_client, auth_headers) -> None:
        from app.modules.qqbot.subscription.schema import QqBotSubscriptionCreateSchema

        service = SubscriptionService.instance()
        owner_id = 88880002
        first_group, second_group = 888800021, 888800022

        def create(command, target_type, target_id, cron, schedule_text, *, enabled=True):
            return test_client.portal.call(
                service.create_subscription,
                QqBotSubscriptionCreateSchema(
                    owner_user_id=owner_id, command=command, target_type=target_type, target_id=target_id,
                    cron=cron, schedule_text=schedule_text, enabled=enabled,
                ),
            ).id

        def query(path, **params):
            response = test_client.get(f"/qqbot/subscription/{path}", headers=auth_headers, params={"owner_user_id": owner_id, **params})
            assert response.status_code == 200, response.text
            return response.json()["data"]

        daily_first = create("日报", "group", first_group, "0 8 * * *", "每天 08:00")
        daily_second = create("日报", "group", second_group, "30 22 * * *", "每天 22:30", enabled=False)
        daily_extra = create("日报", "group", first_group, "0 11 * * *", "每天 11:00")
        weekly = create("周报", "group", second_group, "0 21 * * 7", "每周日 21:00")
        private_daily = create("日报", "private", first_group, "0 9 * * *", "每天 09:00")
        weather = create("天气", "group", first_group, "0 10 * * *", "每天 10:00")
        try:
            first_page = query("overview", page_size=1)
            assert first_page["total"] == 4 and first_page["has_next"]
            assert first_page["items"] == [{
                "id": "report:日报", "report_command": "日报", "group_count": 2, "subscription_count": 3, "enabled_count": 2,
            }]
            assert query("overview", page_no=2, page_size=1)["items"][0]["report_command"] == "周报"
            assert [row["id"] for row in query("overview", page_no=2, page_size=2)["items"]] == [weather, private_daily]
            assert query("overview", enabled=False)["items"][0]["group_count"] == 1

            detail = query("list", report_command="日报", page_size=2)
            assert detail["total"] == 3 and detail["has_next"]
            assert [(row["target_id"], row["schedule_text"]) for row in detail["items"]] == [
                (first_group, "每天 11:00"), (second_group, "每天 22:30"),
            ]
            assert query("list", report_command="日报", page_no=2, page_size=2)["items"][0]["id"] == daily_first
            assert query("list", report_command="周报")["items"][0]["id"] == weekly
            assert query("list", report_command="日报", command="周")["total"] == 0
            assert query("list", report_command="日报", target_type="private")["total"] == 0
            assert [row["id"] for row in query("list", report_command="日报", target_id=first_group)["items"]] == [daily_extra, daily_first]

            updated = test_client.put(f"/qqbot/subscription/{daily_second}/state", headers=auth_headers, json={"enabled": True})
            assert updated.status_code == 200, updated.text
            assert query("overview")["items"][0]["enabled_count"] == 3
        finally:
            test_client.portal.call(service.delete_subscriptions, [daily_first, daily_second, daily_extra, weekly, private_daily, weather])

    def test_access_roundtrip(self, test_client, auth_headers) -> None:
        """名单接口：添加（系统级·群）→ 按条件查询 → 批量删除"""
        create_resp = test_client.post(
            "/qqbot/access/create",
            headers=auth_headers,
            json={"scope": "global", "target_type": "group", "target_id": 999999001, "remark": "接口测试"},
        )
        assert create_resp.status_code == 200
        assert create_resp.json()["success"] is True
        rule_id = create_resp.json()["data"]["id"]

        list_resp = test_client.get(
            "/qqbot/access/list",
            headers=auth_headers,
            params={"scope": "global", "target_id": 999999001},
        )
        assert list_resp.status_code == 200
        body = list_resp.json()
        assert body["data"]["total"] == 1
        assert body["data"]["items"][0]["remark"] == "接口测试"
        assert body["data"]["items"][0]["target_type"] == "group"

        delete_resp = test_client.request("DELETE", "/qqbot/access/delete", headers=auth_headers, json=[rule_id])
        assert delete_resp.status_code == 200


class TestQqBotServiceLifecycle:
    """服务生命周期：真实加载 qq_plugins 目录下的插件"""

    async def test_start_loads_plugins_and_stop(self) -> None:
        service = QqBotService.instance()
        started = await service.start()
        assert started is True

        names = [p["name"] for p in PluginService.instance().list_plugins()]
        assert "weather" in names
        assert "subscription" in names

        weather = next(p for p in PluginService.instance().list_plugins() if p["name"] == "weather")
        assert any(c["name"] == "天气" for c in weather["commands"])
        assert any(t["name"] == "query_weather" for t in weather["tools"])

        await service.stop()
        assert service.started is False

    async def test_unload_keeps_plugin_recoverable(self) -> None:
        """卸载后插件仍列在列表中（loaded=False），可通过单个「加载」恢复（无需全量热重载）"""
        from app.core.database import async_engine

        service = QqBotService.instance()
        plugins = PluginService.instance()
        if service.started:
            await service.stop()
        await async_engine.dispose()
        await _ensure_test_db()
        await service.start()
        try:
            await plugins.unload_plugin("weather")

            rows = plugins.list_plugins()
            weather = next(item for item in rows if item["name"] == "weather")
            assert weather["loaded"] is False  # 不消失：以「已卸载」状态保留在列表中
            assert weather["commands"] == [] and weather["tools"] == []

            await plugins.reload_plugin("weather")  # 单个恢复（前端「加载」按钮）

            rows = plugins.list_plugins()
            weather = next(item for item in rows if item["name"] == "weather")
            assert weather["loaded"] is True
            assert any(c["name"] == "天气" for c in weather["commands"])
            assert any(t["name"] == "query_weather" for t in weather["tools"])
        finally:
            await service.stop()


# ================================================= #
# ************** AI 工具上下文与订阅工具 ************* #
# ================================================= #


async def _ensure_test_db() -> None:
    """确保测试库已建表并初始化（幂等）；支持这些用例脱离全套件独立运行"""
    from app.scripts.initialize import InitializeData

    await InitializeData().init_db()
class TestAiToolContext:
    """AI 工具上下文（contextvar）：@ai_tool 方法据此获知「谁在问」"""

    def test_context_set_get_reset(self) -> None:
        from app.modules.qqbot.core.base import (
            AiToolContext,
            get_ai_tool_context,
            reset_ai_tool_context,
            set_ai_tool_context,
        )

        host = _FakeHost()
        message = _make_message()
        assert get_ai_tool_context() is None

        token = set_ai_tool_context(AiToolContext(host=host, message=message, conversation_key="group:100"))
        try:
            ctx = get_ai_tool_context()
            assert ctx is not None
            assert ctx.is_group is True
            assert ctx.group_id == 100
            assert ctx.user_id == 1
            assert ctx.sender_nickname == "测试者"
            assert ctx.conversation_key == "group:100"
        finally:
            reset_ai_tool_context(token)
        assert get_ai_tool_context() is None  # 重置后恢复为空


class TestSubscriptionAiTools:
    """订阅插件的 AI 工具：AI 对话中可创建/查询/取消/启停定时任务"""

    def test_tools_collected(self, tmp_path: Path) -> None:
        from qq_plugins.subscription.plugin import SubscriptionPlugin

        instance = SubscriptionPlugin(PluginMeta(name="subscription"), PluginContext(host=_FakeHost(), plugin_dir=tmp_path, plugin_name="subscription"))
        tools = collect_ai_tool_methods(instance)
        assert set(tools) == {"create_scheduled_task", "list_my_scheduled_tasks", "cancel_scheduled_task", "toggle_scheduled_task"}

    def test_tool_schema_has_no_reserved_param_names(self, tmp_path: Path) -> None:
        """回归防护：参数名 args/kwargs 会被 LangChain 转为变长参数（v__args），导致调用必失败"""
        from langchain_core.tools import StructuredTool

        from qq_plugins.subscription.plugin import SubscriptionPlugin

        instance = SubscriptionPlugin(PluginMeta(name="subscription"), PluginContext(host=_FakeHost(), plugin_dir=tmp_path, plugin_name="subscription"))
        for tool_name, (_spec, method) in collect_ai_tool_methods(instance).items():
            tool = StructuredTool.from_function(coroutine=method, name=tool_name, description="t")
            assert "v__args" not in tool.args, f"工具 {tool_name} 的 schema 出现变长参数（参数名冲突）"
            assert "v__kwargs" not in tool.args, f"工具 {tool_name} 的 schema 出现变长参数（参数名冲突）"

    async def test_tool_requires_conversation_context(self, tmp_path: Path) -> None:
        """无 AI 对话上下文时（如被误用）工具应给出提示而非报错"""
        from qq_plugins.subscription.plugin import SubscriptionPlugin

        instance = SubscriptionPlugin(PluginMeta(name="subscription"), PluginContext(host=_FakeHost(), plugin_dir=tmp_path, plugin_name="subscription"))
        result = await instance.tool_create_subscription(schedule="每天08:00", command="天气", command_args="北京")
        assert "只能在 QQ 对话中调用" in result

    async def test_tool_full_lifecycle(self) -> None:
        """真实链路：创建 → 查询 → 停用 → 取消（走测试数据库）

        注意：插件由加载器以唯一模块命名空间动态导入，勿与静态导入的类做 isinstance 比较。
        """
        import re

        from app.core.database import async_engine
        from app.modules.qqbot.core.base import AiToolContext, reset_ai_tool_context, set_ai_tool_context

        service = QqBotService.instance()
        if service.started:  # 隔离前置测试可能残留的运行状态
            await service.stop()
        # 丢弃连接池中的旧连接：测试可能跨事件循环运行，避免复用到其他循环创建的连接
        await async_engine.dispose()
        await _ensure_test_db()
        await service.start()
        try:
            loaded = service.plugins.get("subscription")
            assert loaded is not None
            instance = loaded.instance

            token = set_ai_tool_context(AiToolContext(host=_FakeHost(), message=_make_message(), conversation_key="group:100"))
            try:
                created = await instance.tool_create_subscription(schedule="每天08:00", command="天气", command_args="北京")
                assert "已创建" in created
                match = re.search(r"编号 (\d+)", created)
                assert match is not None
                subscription_id = int(match.group(1))

                listed = await instance.tool_list_subscriptions()
                assert f"[{subscription_id}]" in listed
                assert "北京" in listed

                toggled = await instance.tool_toggle_subscription(subscription_id, False)
                assert "已停用" in toggled

                cancelled = await instance.tool_cancel_subscription(subscription_id)
                assert "已取消" in cancelled
            finally:
                reset_ai_tool_context(token)
        finally:
            await service.stop()

    def test_can_manage_group_reports(self) -> None:
        """群成员管理权限：自己的订阅、本群日报/周报可管，其他群的不可管"""
        from types import SimpleNamespace

        from qq_plugins.subscription.plugin import SubscriptionPlugin

        def sub(owner: int, target_type: str, target_id: int, command: str):
            return SimpleNamespace(owner_user_id=owner, target_type=target_type, target_id=target_id, command=command)

        # 自己的订阅 → 可管理
        own = sub(123, "group", 999, "天气")
        assert SubscriptionPlugin._can_manage(own, 123, is_group=True, group_id=999) is True

        # 本群日报/周报（系统创建 owner=0）→ 群聊下任意成员可管理
        report = sub(0, "group", 999, "日报")
        assert SubscriptionPlugin._can_manage(report, 456, is_group=True, group_id=999) is True
        weekly = sub(0, "group", 999, "周报")
        assert SubscriptionPlugin._can_manage(weekly, 456, is_group=True, group_id=999) is True

        # 私聊下不可管理系统日报
        assert SubscriptionPlugin._can_manage(report, 456, is_group=False, group_id=0) is False

        # 其他群的日报 → 不可管理
        other = sub(0, "group", 888, "日报")
        assert SubscriptionPlugin._can_manage(other, 456, is_group=True, group_id=999) is False

        # 别人的订阅 → 不可管理
        others = sub(789, "group", 999, "天气")
        assert SubscriptionPlugin._can_manage(others, 456, is_group=True, group_id=999) is False


class TestSubscriptionQuery:
    """订阅查询条件：发送目标 / 创建者 / 最近执行时间（时段）"""

    async def test_query_filters(self) -> None:
        from datetime import datetime, timedelta

        from app.core.base_schema import AuthSchema, CoreUserSchema
        from app.core.database import async_db_session, async_engine
        from app.modules.qqbot.subscription.crud import QqBotSubscriptionCRUD
        from app.modules.qqbot.subscription.schema import QqBotSubscriptionCreateSchema, SubscriptionQueryParam

        service = QqBotService.instance()
        subscription_service = SubscriptionService.instance()
        if service.started:
            await service.stop()
        await async_engine.dispose()
        await _ensure_test_db()
        await service.start()
        system_auth = AuthSchema(
            user=CoreUserSchema(id=0, username="system", name="系统任务", is_superuser=True),
            permissions=["*:*:*"],
        )
        owner = 88880001
        try:
            group_sub = await subscription_service.create_subscription(
                QqBotSubscriptionCreateSchema(
                    name="查询测试-群订阅",
                    owner_user_id=owner,
                    target_type="group",
                    target_id=680896908,
                    command="天气",
                    args="北京",
                    cron="0 8 * * *",
                    schedule_text="每天 08:00",
                )
            )
            private_sub = await subscription_service.create_subscription(
                QqBotSubscriptionCreateSchema(
                    name="查询测试-私聊订阅",
                    owner_user_id=owner,
                    target_type="private",
                    target_id=owner,
                    command="天气",
                    args="上海",
                    cron="0 9 * * *",
                    schedule_text="每天 09:00",
                )
            )
            # 给私聊订阅写入一次执行时间（用于时段查询）
            async with async_db_session() as session, session.begin():
                crud = QqBotSubscriptionCRUD(system_auth, session)
                await crud.mark_run(private_sub.id, result="测试执行")

            async def query(**kwargs):
                async with async_db_session() as session, session.begin():
                    return await subscription_service.page_subscriptions(
                        system_auth, session, page_no=1, page_size=50, search=SubscriptionQueryParam(**kwargs)
                    )

            # 1) 发送目标类型：群聊
            result = await query(target_type="group", owner_user_id=owner)
            assert [item.id for item in result.items] == [group_sub.id]

            # 2) 发送目标类型：私聊
            result = await query(target_type="private", owner_user_id=owner)
            assert [item.id for item in result.items] == [private_sub.id]

            # 3) 创建者：同一创建者的两条都在
            result = await query(owner_user_id=owner)
            assert {item.id for item in result.items} == {group_sub.id, private_sub.id}

            # 4) 最近执行时间（时段）：覆盖现在 → 仅命中执行过的私聊订阅
            now = datetime.now()
            fmt = "%Y-%m-%d %H:%M:%S"
            result = await query(
                owner_user_id=owner,
                last_run_time=[(now - timedelta(minutes=5)).strftime(fmt), (now + timedelta(minutes=5)).strftime(fmt)],
            )
            assert [item.id for item in result.items] == [private_sub.id]

            # 5) 时段落在过去 → 不命中
            result = await query(
                owner_user_id=owner,
                last_run_time=[(now - timedelta(days=2)).strftime(fmt), (now - timedelta(days=1)).strftime(fmt)],
            )
            assert result.items == []

            # 6) 按插件筛选：weather 插件（命令「天气」）命中两条
            result = await query(plugin="weather", owner_user_id=owner)
            assert {item.id for item in result.items} == {group_sub.id, private_sub.id}

            # 7) 按插件筛选：不存在的插件 → 空结果
            result = await query(plugin="nonexistent_plugin", owner_user_id=owner)
            assert result.items == []
        finally:
            await subscription_service.delete_subscriptions([group_sub.id, private_sub.id])
            await service.stop()


# ================================================= #
# ********* 访问名单（插件黑/白名单 + 全局黑名单） ***** #
# ================================================= #


class TestAccessControl:
    """访问名单判定与拦截"""

    def test_check_plugin_allowed_pure_logic(self) -> None:
        """纯逻辑：无名单默认放行；黑名单命中拒绝；白名单仅命中放行"""
        service = AccessService()

        # 无名单配置 → 默认允许（默认黑名单且名单为空）
        assert service.check_plugin_allowed("weather", group_id=1, user_id=2) is True

        # 黑名单模式：命中群/人 → 拒绝
        service._plugin_scope = {"weather": ("blacklist", {100}, {200})}
        assert service.check_plugin_allowed("weather", group_id=100, user_id=2) is False
        assert service.check_plugin_allowed("weather", group_id=999, user_id=2) is True
        assert service.check_plugin_allowed("weather", group_id=None, user_id=200) is False
        assert service.check_plugin_allowed("weather", group_id=None, user_id=201) is True

        # 白名单模式：仅命中放行；空白名单 → 全部拒绝
        service._plugin_scope = {"weather": ("whitelist", {100}, set())}
        assert service.check_plugin_allowed("weather", group_id=100, user_id=2) is True
        assert service.check_plugin_allowed("weather", group_id=999, user_id=2) is False
        service._plugin_scope = {"weather": ("whitelist", set(), set())}
        assert service.check_plugin_allowed("weather", group_id=100, user_id=2) is False

    def test_is_globally_blocked_pure_logic(self) -> None:
        """系统级黑名单：命中群或人即拦截（不看插件）"""
        service = AccessService()
        service._global_block_groups = {100}
        service._global_block_users = {200}
        assert service.is_globally_blocked(group_id=100, user_id=1) is True
        assert service.is_globally_blocked(group_id=None, user_id=200) is True
        assert service.is_globally_blocked(group_id=101, user_id=201) is False

    async def test_access_rule_lifecycle_and_cache(self) -> None:
        """真实链路：名单增删后缓存即时生效；白名单约束命令执行；全局黑名单判定"""
        from app.core.database import async_engine
        from app.core.exceptions import CustomException
        from app.modules.qqbot.access.schema import AccessRuleCreateSchema

        service = QqBotService.instance()
        access = AccessService.instance()
        plugins = PluginService.instance()
        if service.started:
            await service.stop()
        await async_engine.dispose()
        await _ensure_test_db()
        await service.start()
        plugin_rule_id: int | None = None
        global_rule_ids: list[int] = []
        try:
            # 初始：weather 无名单 → 允许
            assert access.check_plugin_allowed("weather", group_id=111) is True

            # 切白名单 + 仅放行群 111
            await plugins.update_plugin_state("weather", scope_mode="whitelist")
            rule = await access.create_access_rule(
                AccessRuleCreateSchema(scope="plugin", plugin_name="weather", target_type="group", target_id=111)
            )
            plugin_rule_id = rule.id
            assert access.check_plugin_allowed("weather", group_id=111) is True
            assert access.check_plugin_allowed("weather", group_id=222) is False

            # execute_command（订阅执行等程序化调用）同样受名单约束
            blocked_msg = service.build_virtual_message(user_id=1, nickname="t", text="#天气 北京", target_type="group", target_id=222)
            with pytest.raises(CustomException):
                await service.execute_command("天气", "北京", message=blocked_msg)

            # 系统级黑名单：群/人分开命中
            group_rule = await access.create_access_rule(AccessRuleCreateSchema(scope="global", target_type="group", target_id=680896908))
            user_rule = await access.create_access_rule(AccessRuleCreateSchema(scope="global", target_type="private", target_id=1442348458))
            global_rule_ids = [group_rule.id, user_rule.id]
            assert access.is_globally_blocked(group_id=680896908, user_id=1) is True
            assert access.is_globally_blocked(group_id=1, user_id=1442348458) is True
            assert access.is_globally_blocked(group_id=2, user_id=3) is False

            # 删除 → 缓存即时恢复
            await access.delete_access_rules(global_rule_ids)
            global_rule_ids = []
            assert access.is_globally_blocked(group_id=680896908, user_id=1442348458) is False
        finally:
            await plugins.update_plugin_state("weather", scope_mode="blacklist")
            cleanup_ids = ([plugin_rule_id] if plugin_rule_id else []) + global_rule_ids
            if cleanup_ids:
                await access.delete_access_rules(cleanup_ids)
            await service.stop()

    async def test_ai_tool_guard_blocks_by_access(self) -> None:
        """AI 工具守卫：不在名单内 → 返回拦截原因；在名单内 → 正常执行；schema 不被包装破坏"""
        from app.core.database import async_engine
        from app.modules.qqbot.access.schema import AccessRuleCreateSchema
        from app.modules.qqbot.core.base import AiToolContext, reset_ai_tool_context, set_ai_tool_context

        service = QqBotService.instance()
        access = AccessService.instance()
        plugins = PluginService.instance()
        subscriptions_service = SubscriptionService.instance()
        if service.started:
            await service.stop()
        await async_engine.dispose()
        await _ensure_test_db()
        await service.start()
        rule_id: int | None = None
        try:
            await plugins.update_plugin_state("subscription", scope_mode="whitelist")
            rule = await access.create_access_rule(
                AccessRuleCreateSchema(scope="plugin", plugin_name="subscription", target_type="group", target_id=777)
            )
            rule_id = rule.id

            tools = {tool.name: tool for tool in service.ai._build_tools()}
            tool = tools["create_scheduled_task"]
            # 守卫包装不破坏参数 schema
            assert {"schedule", "command", "command_args"} <= set(tool.args)
            assert "v__args" not in tool.args

            # 会话来自群 888（不在白名单）→ 拦截，不创建订阅
            token = set_ai_tool_context(AiToolContext(host=service, message=_make_message(), conversation_key="group:888"))
            try:
                blocked = await tool.ainvoke({"schedule": "每天08:00", "command": "天气", "command_args": "北京"})
            finally:
                reset_ai_tool_context(token)
            assert "未对当前会话开放" in str(blocked)

            # 会话来自群 777（白名单内）→ 放行，真正创建订阅
            whitelist_msg = GroupMessage(
                message_id=11,
                time=0,
                user_id=9527,
                self_id=2,
                raw_message="",
                message=[],
                sender=Sender(user_id=9527, nickname="白名单用户"),
                group_id=777,
                group_name="白名单群",
            )
            token = set_ai_tool_context(AiToolContext(host=service, message=whitelist_msg, conversation_key="group:777"))
            try:
                allowed = await tool.ainvoke({"schedule": "每天08:00", "command": "天气", "command_args": "北京"})
            finally:
                reset_ai_tool_context(token)
            assert "已创建" in str(allowed)
        finally:
            subscriptions = await subscriptions_service.list_user_subscriptions(9527)
            if subscriptions:
                await subscriptions_service.delete_subscriptions([sub.id for sub in subscriptions])
            await plugins.update_plugin_state("subscription", scope_mode="blacklist")
            if rule_id:
                await access.delete_access_rules([rule_id])
            await service.stop()
