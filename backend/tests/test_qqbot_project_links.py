"""项目链接由 QQ Agent 核心提供，无需加载插件或连接 QQ。"""

import json
from types import SimpleNamespace

from app.modules.qqbot.core.service import QqBotService


async def test_project_links_are_bound_to_agent_without_plugins(monkeypatch):
    bot = QqBotService()
    monkeypatch.setattr(bot.plugins, "collect_enabled_tools", lambda: [])
    monkeypatch.setattr(bot.ai, "_build_llm", lambda config: None)
    monkeypatch.setattr(
        "app.modules.qqbot.core.ai_chat.create_agent",
        lambda model, tools, **kwargs: (tools, kwargs["system_prompt"]),
    )

    tools, prompt = bot.ai._get_agent({"system_prompt": "自定义人格"})
    assert prompt.startswith("自定义人格")
    assert "调用 get_project_links" in prompt
    tool = next(tool for tool in tools if tool.name == "get_project_links")
    assert tool.args == {}
    assert json.loads(await tool.ainvoke({})) == {
        "gitee_source": "https://gitee.com/asdnasda/whalechan-qqbot-open",
        "github_source": "https://github.com/a1442348458-design/whalechan-qqbot-open",
        "release_downloads": "https://github.com/a1442348458-design/whalechan-releases/releases",
    }
    tools, _ = bot.ai._get_agent({"tools_enabled": False})
    assert tools == []


async def test_project_links_keep_builtin_name_on_plugin_collision(monkeypatch):
    bot = QqBotService()

    async def other_links() -> str:
        return "plugin result"

    plugin = SimpleNamespace(meta=SimpleNamespace(name="custom"))
    spec = SimpleNamespace(description="Another plugin tool.")
    monkeypatch.setattr(
        bot.plugins, "collect_enabled_tools", lambda: [(plugin, "get_project_links", other_links, spec)]
    )
    tools = {tool.name: tool for tool in bot.ai._build_tools()}
    assert "github_source" in json.loads(await tools["get_project_links"].ainvoke({}))
    assert await tools["custom_get_project_links"].ainvoke({}) == "plugin result"
