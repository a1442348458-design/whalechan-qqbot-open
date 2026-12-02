# QQ 机器人插件开发规范（WhaleChan）

本规范适用于 WhaleChan 项目的 **QQ 机器人插件**（二开）开发。插件是可热加载、可开关、
可被 AI（LangChain）作为工具调用的独立功能单元。读完本文即可动手写插件，无需理解框架内部。

## 1. 插件放哪里

```
backend/qq_plugins/            ← 插件根目录（QQBOT_PLUGIN_DIR 可配置，默认 qq_plugins）
├── weather/                   ← 每个插件一个目录，目录名 = 插件名（小写下划线）
│   ├── plugin.toml            ← 元数据（必填）
│   └── plugin.py              ← 实现（必填，定义 QQPlugin 子类）
├── petpet/
│   ├── plugin.toml
│   ├── plugin.py
│   └── data/                  ← 插件自带的资源文件（图片/字体/素材等），可自由组织
├── trpg/                      ← 多文件插件（可选）：除 plugin.py 外可拆辅助模块
│   ├── plugin.toml
│   ├── plugin.py              ← 入口（用相对导入引用同级模块）
│   ├── dice.py                ← 辅助模块，plugin.py 里 `from .dice import parse_roll`
│   └── prompts.py             ← 辅助模块，plugin.py 里 `from .prompts import build_dm_prompt`
├── subscription/
└── fake_message/
```

- **规则**：目录名即插件名；目录必须同时含 `plugin.py` 与 `plugin.toml` 才会被扫描加载。
- 下划线开头的目录（`_xxx`）会被忽略，可用于临时/禁用插件。
- 默认**单文件自包含**（逻辑都写在 `plugin.py`，最省事）；逻辑多时可拆多文件，见 §2.3。
- 新增插件只需新建目录 → 框架热加载（`#帮助` / 管理端「热重载全部插件」）即生效。

## 2. plugin.toml 元数据

```toml
# 天气查询插件元数据
name = "weather"          # 唯一标识（默认目录名）
title = "天气查询"         # 显示名
version = "1.0.0"
description = "查询指定城市的实时天气（数据来源 wttr.in，免费无需密钥）"   # 面向管理员/AI 的技术说明
help = "查某个城市的实时天气"                                            # 面向普通用户的一句话（帮助图）
author = ""
enabled = true            # 默认是否启用
as_tool = true            # 默认是否可被 AI 作为工具调用
show_in_help = true       # 是否在帮助图/帮助清单中展示（false = 隐藏）
```

- `name` 全局唯一（缺省取目录名）；`enabled` / `as_tool` / `show_in_help` 都是**首次加载的默认值**，
  之后以管理端持久化状态为准。
- **所有插件都应尽量提供 `@ai_tool` 并设置 `as_tool = true`**，让 AI 能调用它。

### 2.1 `description` 与 `help` 面向不同读者（务必分开写）

| 字段 | 给谁看 | 允许的内容 | 出现位置 |
|------|--------|-----------|---------|
| `description` | 管理员 / AI | 技术细节：数据源、后台维护入口、依赖、实现要点 | 管理端插件列表、AI 判断工具用途 |
| `help` | **群成员** | 一句口语化的「能干什么」，**禁止开发/管理术语** | **帮助图**里插件名下的一行小字 |

- 帮助图**优先取 `help`，为空才回退 `description`**（`service._send_help`）。
- ⚠️ 反例（踩过坑）：`help`/`description` 混用时，帮助图里曾出现「图片与含义可在后台表情包页维护」
  「数据优先取 NapCat 历史接口」这类话——**群成员看不懂也没用**。正确写法：`help = "根据聊天情绪，自动发一张应景的表情包"`。

### 2.2 `show_in_help` —— 不出现在帮助图

设为 `false` 的插件**不进帮助图**（帮助图是给普通群成员看的），但**插件本体、`#命令`、`@ai_tool` 照常可用**。
两类典型场景：

| 场景 | 例子 |
|------|------|
| 纯给 agent 用的能力（用户不需要知道） | `ai_emoji`（AI 按情绪自动发表情包） |
| 管理/私用类功能 | `fake_message`（伪造聊天记录，`#伪造`） |

### 2.3 多文件插件（可选）

加载器以**包式 spec** 导入 `plugin.py`（把插件目录注册为该模块的包路径），因此插件目录可以拆成多个文件，
辅助模块用**相对导入**引用即可：

```python
# qq_plugins/trpg/plugin.py
from .dice import check_coc, parse_roll          # 同级模块 → 相对导入
from .prompts import build_dm_prompt
```

- **只能相对导入**（`from .x import y`）；绝对导入（`from dice import y`）会失败；
- 子模块以 `<插件模块名>.<模块名>` 注册，插件卸载 / 热重载时框架会一并清理，不留旧引用；
- 辅助模块名避免与标准库/项目包重名（会污染 `sys.modules`）；
- 典型拆分：`prompts.py`（提示词常量）、`dice.py`（纯逻辑）、`render.py`（图片渲染）；
- 参考实现：`qq_plugins/trpg/`（`plugin.py` + `dice.py` + `prompts.py`）。

> ⚠️ **历史坑（已修复，务必理解现象）**：旧版加载器以**顶层模块**导入 `plugin.py`（无 `__package__`），
> 相对导入会抛 `ImportError: attempted relative import with no known parent package`。
> 而加载失败会被**静默跳过**（只写一条 `插件导入失败: xxx` 日志，不影响其他插件）——
> 现象是「后端正常启动、其他插件都在，唯独这个插件的命令不注册、帮助图里也没有它」。
> 现在 `loader._import_module` 用 `submodule_search_locations` 生成包式 spec 修复了该问题；
> 回归测试：`tests/test_qqbot.py::TestPluginManager::test_multi_file_plugin_relative_import`。
> **排查「插件没生效」时，第一步就是看后端日志有没有 `插件导入失败`。**

## 3. 最小插件骨架

```python
from app.modules.qqbot.core.base import CommandContext, QQPlugin, command

class MyPlugin(QQPlugin):
    @command("打招呼", help="说你好", usage="#打招呼")
    async def cmd_hello(self, ctx: CommandContext) -> str:
        return "你好呀~"
```

- 插件类继承 `QQPlugin`，框架会读取 `plugin.toml` 注入 `self.meta`、`self.context`。
- **只 import `app.modules.qqbot.core.base`**（框架基座），不要 import 框架内部实现。

## 4. 能力声明与钩子

### 4.1 `@command` —— `#命令 参数` 触发

```python
@command("天气", help="查询天气", usage="#天气 北京")
async def cmd_weather(self, ctx: CommandContext) -> str:
    ...
```

- 方法签名固定 `async def xxx(self, ctx: CommandContext) -> str | None`；
- **返回值 str** → 自动回复到来源会话；返回 `None` → 表示插件已自行回复（不再重复回复）；
- 命令名全局唯一，冲突保留先注册者。

### 4.2 `@ai_tool` —— 供 AI（LangChain）按意图调用

```python
@ai_tool(name="query_weather", description="查询城市天气。参数 city：城市名，如北京")
async def query_weather(self, city: str) -> str:
    ...
```

- **方法参数带类型注解**（自动生成工具入参 schema），**返回值必须是 str**；
- **参数名避开 `args` / `kwargs`**（会被 LangChain 当成变长参数导致调用失败，用 `command_args` 等替代）；
- 用户在群聊 `@机器人` 或私聊提问时，AI 依据 `description` 判断是否调用本工具；
- `as_tool` 开关关闭的插件，其工具不会暴露给 AI；
- **框架内置工具**：框架额外注入不受插件开关约束的内置工具（`show_help` 发送帮助菜单图片）；
  **插件自己的"帮助/列表"能力也应做成 `@ai_tool`**（如 petpet 的 `petpet_help` 发送合并转发帮助），
  这样用户问「有哪些表情 / 怎么用」时 AI 能直接调用，而不是只能靠 `#命令`。

### 4.3 `get_keywords` + `on_keyword` —— 关键词触发（无需 `#`、无需 @）

```python
def get_keywords(self) -> dict[str, str]:
    """返回 关键词 -> 描述 映射（框架据此建立全局索引）"""
    return {"摸头": "摸摸头", "pet": "petpet 帮助"}

async def on_keyword(self, ctx: CommandContext) -> str | None:
    # ctx.command = 命中的关键词；ctx.args = 关键词之后的剩余参数
    ...
```

- 消息纯文本按空白切分取**首个词**，与全局关键词索引精确匹配即触发；
- 触发优先级：`#命令` 路由 → 帮助 → 关键词 → 插件消息兜底（`on_fallback`）→ AI 聊天（@机器人 / 主人 / 私聊）。

### 4.4 `on_fallback` —— 消息兜底（接管普通群聊消息）

适合「接管未被命令 / 关键词命中、也非 @机器人 / 主人 / 私聊的普通群聊消息」的场景（典型：AI 概率自动回复）：

```python
from app.modules.qqbot.core.base import AiToolContext, QQPlugin

class MyPlugin(QQPlugin):
    async def on_fallback(self, ctx: AiToolContext) -> bool:
        # 读管理端配置（如概率自动回复的概率值）；配置缺失时用兜底默认
        config = await ctx.host.get_ai_runtime_config()
        probability = float((config or {}).get("auto_reply_probability") or 0.05)
        if probability <= 0 or random.random() >= probability:
            return False
        return await ctx.host.trigger_ai_reply(ctx.message, ctx.message.plain_text)
```

- 仅对「群聊普通消息」调用（@机器人 / 主人 / 私聊由框架直接交给 AI，不走本钩子）；
- 按加载顺序依次调用各启用插件，**返回 `True` 表示已接管**（停止后续 AI 聊天兜底）；
- 调用前框架已统一完成插件级黑/白名单校验，插件无需重复检查；
- `ctx.host.trigger_ai_reply(message, text)` 触发 AI 回复；`ctx.host.get_ai_runtime_config()` 读 AI 运行时配置（含 `auto_reply_probability`；勿外传 api_key）；
- 高频钩子（每条消息都会调用）里读配置**务必加缓存**（参考 ai_auto_reply 的 10 秒 TTL 缓存）；
- 完整示例见 `qq_plugins/ai_auto_reply/plugin.py`。

### 4.5 `on_message` —— 消息观察（只读，不接管）

适合「记录 / 统计 / 审计」类场景（典型：群日报逐条落库）。**每条**真实消息都会调用一次：

```python
from app.modules.qqbot.core.base import MessageSourceContext, QQPlugin

class MyPlugin(QQPlugin):
    async def on_message(self, ctx: MessageSourceContext) -> None:
        if not ctx.is_group:
            return
        # 记录 / 统计（保持轻量，高频调用）
```

- 接收**全部**消息（含纯图片等非文本；机器人自己的消息与系统黑名单命中除外），**先于**命令/关键词/兜底/AI 被调用；
- **返回值被忽略**，不能借此接管消息流程（要接管用 `on_fallback`）；
- 调用前框架已统一完成插件级黑/白名单校验；单插件抛错被框架隔离，不影响其他插件；
- 高频钩子：实现保持轻量；完整示例见 `qq_plugins/group_report/plugin.py`（消息落库 + 日报/周报）。

### 4.6 生命周期

```python
async def on_load(self) -> None:      # 加载完成：读资源、建缓存、起后台任务
async def on_unload(self) -> None:    # 卸载：务必清理资源，否则热重载会泄漏
```

## 5. 上下文能力（CommandContext / AiToolContext）

命令用 `ctx`（CommandContext）；AI 工具内用 `get_ai_tool_context()` 拿 `ctx`（AiToolContext）。
两者都继承 `MessageSourceContext`，提供相同的来源与发送能力：

| 写法 | 说明 |
|------|------|
| `ctx.user_id` / `ctx.group_id` / `ctx.is_group` | 发送者 / 来源群 / 是否群聊 |
| `ctx.sender_nickname` / `ctx.message_id` | 发送者昵称 / 原消息 ID |
| `ctx.args` / `ctx.args_text` | 命令参数列表 / 原始参数字符串 |
| `await ctx.reply("文本")` | 回复来源会话（默认引用原消息，`quote=False` 关闭） |
| `await ctx.reply_segments([...])` | 以消息段数组回复（图文混排） |
| `await ctx.reply_forward([nodes])` | 以「聊天记录」（合并转发）回复，见 §7 |
| `await ctx.group_member_nickname(group_id, qq)` | 查群成员昵称（查不到返回空串） |

AI 工具拿上下文：

```python
from app.modules.qqbot.core.base import ai_tool, get_ai_tool_context

@ai_tool(description="给当前用户创建提醒。参数 content：内容")
async def remind(self, content: str) -> str:
    ctx = get_ai_tool_context()
    if ctx is None:
        return "该工具只能在 QQ 对话中调用"
    where = "本群" if ctx.is_group else "私聊"
    return f"已为 {ctx.sender_nickname}({ctx.user_id}) 在{where}创建：{content}"
```

## 6. 发送消息（BotHost 能力）

插件通过上下文/`self.context` 调用宿主发送能力：

| 方法 | 用途 |
|------|------|
| `send_text(text, group_id=..., user_id=...)` | 发送文本 |
| `send_segments([...], group_id=..., user_id=...)` | 发送消息段数组 |
| `send_forward([nodes], group_id=..., user_id=...)` | 发送合并转发（聊天记录） |
| `trigger_ai_reply(message, text)` | 触发一次 AI 回复到来源会话（供 `on_fallback` 等调用，返回是否已接管） |
| `get_ai_runtime_config()` | 读取 AI 运行时配置（含 `auto_reply_probability`；勿外传 api_key） |
| `get_group_list()` | 机器人加入的全部群（含 `group_id` / `group_name`；失败返回空列表） |

图片段格式：`{"type": "image", "data": {"file": "base64://<b64> 或 URL 或本地路径"}}`。

## 7. 合并转发（聊天记录）

把多个 `node` 打包成一个可点开的聊天记录卡片：

```python
nodes = [
    {"user_id": "123", "nickname": "昵称", "content": [{"type": "text", "data": {"text": "你好"}}]},
    {"user_id": "456", "nickname": "昵称2", "content": [{"type": "text", "data": {"text": "你也好"}}]},
]
await ctx.reply_forward(nodes)
```

底层为 NapCat 的 `send_group_forward_msg` / `send_private_forward_msg`，节点格式
`{"type": "node", "data": {"user_id", "nickname", "content": [消息段]}}`。

## 8. 重要约定与坑

1. **import 路径**：业务基类从 `app.modules.qqbot.core.base` 引入（`CommandContext` / `QQPlugin` /
   `ai_tool` / `command` / `get_ai_tool_context`）；渲染图片可复用视觉主题
   `app.modules.qqbot.core.whale_theme`（海洋蓝渐变 / 小鲸鱼 / 波浪，与帮助图、日报卡片风格统一）；
   需要数据层时按需引入 `app.modules.qqbot.<子模块>`。
2. **异步**：`@command` / `@ai_tool` 方法都是 `async`；同步 DB/网络调用会阻塞事件循环。
3. **图片/文件**：Pillow 已可用；HTTP 用 `httpx`；资源放插件自己的 `data/` 目录。
4. **参数命名**：`@ai_tool` 参数避免 `args`/`kwargs`。
5. **命令/关键词冲突**：全局唯一，冲突保留先加载者（加载顺序按目录名排序）。
6. **黑/白名单**：插件命令、关键词、AI 工具都受管理端「名单」约束（框架自动拦截，插件无需处理）。
7. **热加载**：修改 plugin.py 后点管理端「重载」，或重启服务；框架用唯一模块命名空间加载，卸载会清理。
8. **测试**：插件加载/命令/工具收集可用 `PluginManager` + `collect_command_methods` / `collect_ai_tool_methods` 验证，无需连真实服务。
9. **耗时较长的命令/工具**：先**回执**（如「收到，开始生成…」）再出结果，避免用户以为没触发而重复发送；
   同一目标短时间内的重复请求建议做**结果节流复用**（参考 `group_report` 的 `RESULT_CACHE_TTL`）；
   订阅等程序化调用（虚拟消息 `message_id=0`）应跳过回执。
10. **多文件插件**：可拆辅助模块并用**相对导入**（见 §2.3）；插件加载失败会被**静默跳过**
    （只留一条 `插件导入失败` 日志），表现为命令不注册、帮助图无此项——排查先看后端日志。
11. **帮助图可见性**：`help` 写给群成员（**禁开发术语**），`show_in_help = false` 可隐藏（见 §2.1 / §2.2）。
12. **系统自动创建的数据必须可被管理**：框架/插件自动生成的数据（如订阅插件为所有群自动创建的日报/周报）
    若归属为「系统（`owner_user_id=0`）」，再按「只查自己创建的」逻辑就会**永远找不到、用户和 agent 都关不掉**。
    设计权限时预留**两级兜底**：主人可管全部；群成员可管**本群**（参考 `subscription` 插件的
    `_can_manage` / `list_manageable_subscriptions`）。
13. **每用户配额与并发**：用户可自建数据的插件应设上限（参考 `subscription` 的 `MAX_SUBSCRIPTIONS`）
    与并发保护（如 `_generating` 标志），避免被刷爆。

## 9. 参考示例

| 插件 | 演示能力 |
|------|----------|
| `qq_plugins/weather/` | `@command` + `@ai_tool`（最简范例）+ `help` 用户向文案 |
| `qq_plugins/petpet/` | 关键词触发（表情名）+ `get_keywords`/`on_keyword` + 图片生成 |
| `qq_plugins/fake_message/` | `@command` + `@ai_tool` + 合并转发（`reply_forward`）+ `show_in_help=false` |
| `qq_plugins/ai_auto_reply/` | `on_fallback` 消息兜底（概率读机器人配置、默认 5%；黑白名单控制）+ `show_in_help=false`（纯 agent 侧能力） |
| `qq_plugins/ai_emoji/` | `@ai_tool` 按情绪发表情包（`emojis.json` + `images/` 素材）+ `show_in_help=false` |
| `qq_plugins/subscription/` | `@ai_tool` 带上下文（`get_ai_tool_context`）+ 后台调度 + **多级权限**（主人/群成员）+ 配额上限 |
| `qq_plugins/tarot/` | 命令 + 关键词 + `@ai_tool` 三触发；PIL 合成「图片+文字」卡片（素材自带下载脚本） |
| `qq_plugins/group_report/` | NapCat 历史接口翻页取数（本地记录兜底）+ 命令 + `@ai_tool`；触发回执 + 结果节流复用（300s）；jieba + wordcloud 词云 + PIL 长图 + AI 点评 |
| `qq_plugins/trpg/` | **多文件插件**（`plugin.py` + `dice.py` + `prompts.py`）：命令 + 关键词 + `@ai_tool` + `on_fallback` 接管群消息交给 AI DM；骰子表达式（`NdM[klK]±`）与 COC 检定；`on_load` 首次种入内置剧本（表空才种，幂等） |
