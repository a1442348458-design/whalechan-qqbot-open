# QQ 机器人插件开发指南

## Steam 查价与优惠提醒

`steam` 插件提供国区 Steam 查价、新/平史低、目标价提醒、机器人愿望单和喜加一订阅，后台入口为「QQ机器人 → Steam」。史低功能需配置 ITAD API Key，现价、目标价和免费活动无需该密钥。[配置、命令与提醒规则](steam/README.md)。

## 群发消息与表情收集

- **群消息群发（`group_broadcast`）**：后台「QQ机器人 → 群发消息」选择全部群聊或勾选群聊，填写文字、选择图片后确认发送。支持纯文本、纯图片、图文混合；文字在前，图片按选择顺序组成一条QQ消息。最多9张图片，单张5MB、合计10MB，校验真实图片内容；图片随任务上传并在内存中发送，不持久化图片文件，任务状态只返回图片数量。任务在后台逐群执行，可查看成功/失败原因，也可停止后续发送；当前正在发送的消息会等结果返回。访问名单继续生效，普通群成员及 AI 没有群发入口。任务仅保留本进程最后一次结果，重启或热重载后清空，不自动重发。
- **AI 表情包收集（`ai_emoji_collect`）**：仅在用户明确 @机器人要求收藏时，AI 调用 `list_recent_emoji_images` 获取本次请求指向的图片（同条图片、被引用图片或本人 60 秒内最近一次发图），再调用 `collect_emoji` 视觉识别含义、语气和使用场景后入库。引用较早消息里的图片会按消息 ID 实时取回原图再收藏；普通群图片不自动入库，也不额外调用视觉模型。
- 收集仅接受 QQ 图片域名，限制单张 5MB、最多 1000 张，按图片内容去重。插件关闭或来源被访问名单拦截后停止收集。后台「表情包」可按关键词、来源、含义状态查询表格并分页查看，编辑和删除仍即时生效。
- 升级后重启后端以加载插件和补齐菜单，再重新登录后台刷新菜单；如角色未获得新菜单，需要管理员分配菜单权限。部署前端时需重新构建。

在这里（`backend/qq_plugins/`）**新建一个目录就是一个插件**，无需修改框架任何代码。
配合后台的「热重载」按钮或接口，开发过程**无需重启服务**。

---

## 一、目录结构

```
backend/qq_plugins/
└── weather/                  # 插件目录（目录名默认即插件名）
    ├── plugin.toml           # 元数据（必需）
    ├── plugin.py             # 实现（必需，默认单文件自包含）
    └── dice.py               # 可选：辅助模块，plugin.py 里用相对导入引用（from .dice import xxx）
```

> 目录名以 `_` 或 `.` 开头的会被忽略；缺少 `plugin.py` 或 `plugin.toml` 的目录不会被加载。
> 逻辑不多时**单文件写就好**；逻辑多时可以拆多文件（见「四 · 6. 多文件插件」）。

## 二、快速开始（最小插件）

`qq_plugins/hello/plugin.toml`：

```toml
name = "hello"
title = "打招呼"
version = "1.0.0"
description = "示例：命令与 AI 工具"      # 给管理员/AI 看的技术说明
help = "和你打个招呼"                     # 给群成员看的一句话（出现在帮助图）
enabled = true      # 默认是否启用
as_tool = true      # 默认是否可被 AI 作为工具调用
```

`qq_plugins/hello/plugin.py`：

```python
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command


class HelloPlugin(QQPlugin):
    @command("你好", help="和你打招呼", usage="#你好 名字")
    async def hello(self, ctx: CommandContext) -> str:
        name = ctx.args_text or ctx.sender_nickname
        return f"你好，{name}！"

    @ai_tool(description="向指定的人问好。参数 name：要问候的名字")
    async def greet(self, name: str) -> str:
        return f"你好，{name}！很高兴认识你。"
```

完成。此刻：
- 群聊/私聊发送 `#你好 小明` → 机器人回复；
- 用户 `@机器人` 说"帮我跟小明打个招呼" → AI 自动调用 `greet` 工具。

## 三、plugin.toml 配置说明

| 字段 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `name` | str | 目录名 | 插件唯一标识（勿与其他插件重复） |
| `title` | str | name | 显示名（管理界面展示） |
| `version` | str | 1.0.0 | 版本号 |
| `description` | str | "" | **技术说明**：给管理员 / AI 看（管理界面展示），可写数据源、后台维护入口等技术细节 |
| `help` | str | "" | **用户向一句话**：给群成员看，显示在帮助图里插件名下的小字。**不要写开发/管理术语** |
| `author` | str | "" | 作者 |
| `enabled` | bool | true | 首次加载的默认启用状态（被管理界面修改过以后，以持久化状态为准） |
| `as_tool` | bool | true | 默认是否允许被 AI 作为工具调用 |
| `show_in_help` | bool | true | 是否出现在帮助图 / 帮助清单中（`false` = 隐藏） |

> **`description` 与 `help` 面向不同读者，请分别填写。** 帮助图优先取 `help`，没写才回退 `description`。
> 例：`description = "查询指定城市的实时天气（数据来源 wttr.in，免费无需密钥）"`、
> `help = "查某个城市的实时天气"`。
>
> **`show_in_help = false`** 用于「不需要让普通群成员知道」的插件，典型两类：
> ① 纯给 AI/agent 用的能力（如 `ai_emoji` 按情绪自动发图）；② 管理/私用功能（如 `fake_message` 伪造聊天记录）。
> 隐藏**只影响帮助图**，插件本体、`#命令`、`@ai_tool` 全部照常可用。

## 四、plugin.py 编写规范

插件类必须继承 `QQPlugin`，在模块中定义（一个模块一个插件类）。

### 1. 命令：`@command`

```python
@command("天气", help="查询城市实时天气", usage="#天气 北京")
async def cmd_weather(self, ctx: CommandContext) -> str:
    return "回复内容"
```

- 触发方式：`#天气 北京 加参数也没问题`（消息以 `#` 开头的纯文本）；
- 方法固定接收一个 `ctx: CommandContext` 参数；
- **返回值**：字符串 → 自动引用回复到来源会话；返回 `None` → 表示插件已自行回复（不会重复回复）；
- 命令名全局唯一，与其他插件冲突时保留先注册者并记录告警。

#### 1.1 关键词触发：`get_keywords` + `on_keyword`（可选）

适合「说一个词就出结果」的轻量交互（如表情包）：消息**首个词**命中关键词即触发，无需 `#` 前缀、也无需 @机器人。

```python
def get_keywords(self) -> dict[str, str]:
    """返回 关键词 -> 描述 映射（框架据此建立全局索引）"""
    return {"摸头": "摸摸头", "亲亲": "亲一个"}

async def on_keyword(self, ctx: CommandContext) -> str | None:
    # ctx.command = 命中的关键词；ctx.args = 关键词之后的剩余参数
    return f"收到「{ctx.command}」"
```

- **匹配规则**：消息纯文本按空白切分后取**首个词**，与全部插件的关键词索引精确比对；
- **触发优先级**：`#命令` 路由 → 关键词触发 → 插件消息兜底（`on_fallback`）→ AI 聊天（群聊仍须 @机器人）；
- 关键词全局唯一（冲突保留先加载者）；受插件「启用」开关与黑/白名单约束；
- 完整示例见 `qq_plugins/petpet/plugin.py`（表情名 + 中文别名即关键词）。

#### 1.2 消息兜底：`on_fallback`（可选）

适合「接管未被命令 / 关键词命中、也非 @机器人 / 私聊的普通群聊消息」的场景（典型：AI 概率自动回复）：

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

- 仅对「群聊普通消息」调用，主人与普通用户遵循同一规则（@机器人 / 私聊由框架直接交给 AI，不走本钩子）；
- 按加载顺序依次调用各启用插件，**返回 `True` 表示已接管**（停止后续 AI 聊天兜底），返回 `False` 继续下一个插件；
- 调用前框架已统一完成插件级黑/白名单校验，插件无需重复检查；
- `ctx.host.trigger_ai_reply(message, text)`：触发一次 AI 回复到来源会话（返回是否已接管）；
- `ctx.host.get_ai_runtime_config()`：读取 AI 运行时配置（含 `auto_reply_probability` 等；注意返回值含解密后的 `api_key`，请勿外传）；
- 完整示例见 `qq_plugins/ai_auto_reply/plugin.py`。

#### 1.3 消息观察：`on_message`（可选）

适合「记录 / 统计 / 审计」类场景（典型：群日报逐条落库）。**每条**真实消息都会调用一次：

```python
from app.modules.qqbot.core.base import MessageSourceContext, QQPlugin

class MyPlugin(QQPlugin):
    async def on_message(self, ctx: MessageSourceContext) -> None:
        if not ctx.is_group:
            return
        # 记录 / 统计（保持轻量，高频调用）
```

- 接收**全部**消息（含纯图片等非文本消息；机器人自己发送的消息与系统级黑名单命中的消息除外），且**先于**命令 / 关键词 / 兜底 / AI 聊天被调用；
- **返回值被忽略**——插件不能通过本钩子接管消息流程（需要接管请用 `on_fallback`）；
- 调用前框架已统一完成插件级黑/白名单校验；单个插件抛错会被框架隔离，不影响其他插件与消息主流程；
- 完整示例见 `qq_plugins/group_report/plugin.py`（消息落库 + 日报/周报生成）。

### 2. AI 工具：`@ai_tool`

```python
@ai_tool(description="查询指定城市的当前天气。参数 city：城市名，如北京")
async def query_weather(self, city: str) -> str:
    return "北京：晴，24°C"
```

- 当用户 `@机器人` 提问时，AI 会依据 `description` 判断是否调用本工具；
- **方法参数自动生成工具入参 schema**（依赖类型注解，请标注参数类型并写清含义）；
- **参数名请避开 `args` / `kwargs`**：它们会被 LangChain 视为变长参数（调用必失败），如需要可改用 `command_args`、`params` 等名称（框架检测到会输出告警日志）；
- **返回值必须是 str**（作为工具执行结果交给模型）；
- 工具名默认为方法名，重名时自动以「插件名_方法名」消歧；
- 单次 AI 对话最多 30 轮工具调用（框架限制，防死循环）；
- **框架内置工具**：除插件工具外，框架会注入内置工具（不受插件开关约束、始终可用）——目前有
  `show_help`（发送帮助菜单图片，用户问「会什么 / 怎么用 / 帮助」时由 AI 调用）。
  典型做法：插件把自己的"帮助/列表"能力也做成 `@ai_tool`（如 petpet 的 `petpet_help` 发送合并转发帮助）。

### 3. AI 工具如何获知"谁在问"（上下文）

命令有 `ctx` 参数，AI 工具没有——需要来源会话信息的工具（如"给当前用户创建定时任务"），
用 `get_ai_tool_context()` 获取（框架在 AI 对话期间自动注入，非对话场景返回 `None`）：

```python
from app.modules.qqbot.core.base import ai_tool, get_ai_tool_context

@ai_tool(description="给当前用户创建每日提醒。参数 content：提醒内容")
async def remind(self, content: str) -> str:
    ctx = get_ai_tool_context()
    if ctx is None:
        return "该工具只能在 QQ 对话中调用"
    where = "本群" if ctx.is_group else "私聊"
    return f"已为 {ctx.sender_nickname}({ctx.user_id}) 在{where}创建提醒：{content}"
```

上下文提供与命令 `ctx` 相同的来源能力：`user_id` / `is_group` / `group_id` / `message_id` /
`sender_nickname`，以及 `await ctx.reply(...)`（主动回复来源会话）。

> 完整示例见 `qq_plugins/subscription/plugin.py`：创建 / 查询 / 取消 / 启停定时任务的 4 个 AI 工具。

### 4. 生命周期（可选）

```python
async def on_load(self) -> None:
    """插件加载完成：初始化资源（HTTP 客户端、缓存等）"""

async def on_unload(self) -> None:
    """插件卸载：释放资源（务必清理，否则热重载会泄漏）"""
```

### 5. 上下文能力

| 写法 | 说明 |
|------|------|
| `ctx.args` / `ctx.args_text` | 命令参数列表 / 原始参数字符串 |
| `ctx.group_id` / `ctx.user_id` | 来源群 / 来源用户（`ctx.is_group` 判断群聊） |
| `ctx.sender_nickname` / `ctx.message_id` | 发送者昵称 / 原消息 ID |
| `await ctx.reply("文本")` | 回复来源会话（默认引用原消息，`quote=False` 关闭） |
| `await ctx.reply_segments([...])` | 以消息段数组回复（图文混排，段格式见 message 模块） |
| `await ctx.reply_forward([...])` | 以「聊天记录」（合并转发）形式回复，节点格式见下 |
| `await ctx.group_member_nickname(group_id, qq)` | 查询群成员昵称（查不到返回空串） |
| `await ctx.host.get_ai_runtime_config()` | 读取 AI 运行时配置（含 `auto_reply_probability` 等；勿外传 api_key） |
| `await ctx.host.get_group_list()` | 机器人加入的全部群（含 `group_id` / `group_name`；失败返回空列表） |
| `await self.context.send_text(...)` | 主动发送到任意群/人（不依赖来源会话） |
| `self.meta` / `self.context.plugin_dir` | 元数据 / 插件目录（读取插件自带资源文件） |

> 消息段（图片等）用法：`{"type": "image", "data": {"file": "base64://<数据或URL或本地路径>"}}`。
> 合并转发节点格式：`{"user_id": "123", "nickname": "昵称", "content": [消息段数组]}`，
> 多条节点打包成一个可点开的聊天记录卡片（见 `qq_plugins/fake_message/` 示例）。

### 6. 多文件插件（可选）

插件目录**可以拆成多个文件**，辅助模块用**相对导入**引用即可：

```python
# qq_plugins/trpg/plugin.py
from .dice import check_coc, parse_roll          # 同级模块 → 相对导入
from .prompts import build_dm_prompt
```

- **只能用相对导入**（`from .x import y`）；写成绝对导入（`from dice import y`）会失败；
- 子模块以 `<插件模块名>.<模块名>` 注册，插件卸载 / 热重载时会被一并清理，不会残留旧引用；
- 辅助模块名避免与标准库、项目包重名（会污染 `sys.modules`）；
- 典型拆分：`prompts.py`（提示词常量）、`dice.py`（纯逻辑）、`render.py`（图片渲染）；
- 参考实现：`qq_plugins/trpg/`（`plugin.py` + `dice.py` + `prompts.py`）。

## 五、管理接口（供网页调用）

| 接口 | 说明 |
|------|------|
| `GET  /api/v1/qqbot/plugin/list` | 插件列表（命令、AI 工具、开关状态） |
| `PUT  /api/v1/qqbot/plugin/{name}/state` | 修改状态：`{"enabled": true, "as_tool": false}` |
| `POST /api/v1/qqbot/plugin/reload` | **热重载全部插件**（新增/删除/修改目录均生效） |
| `POST /api/v1/qqbot/plugin/{name}/reload` | 热重载单个插件（开发时最常用；已卸载的插件也会从磁盘重新加载恢复） |
| `POST /api/v1/qqbot/plugin/{name}/unload` | 热卸载插件（从运行时移除） |
| `GET  /api/v1/qqbot/status` | 模块总览 |
| `GET  /api/v1/qqbot/ai/config` · `PUT` 同路径 | 读取 / 保存 AI 配置（模型、接口地址、令牌、人设提示词） |
| `POST /api/v1/qqbot/ai/test` | 测试 AI 连通性 |

## 六、热加载开发流程

1. 新建/修改 `qq_plugins/xxx/plugin.py`；
2. 调用 `POST /api/v1/qqbot/plugin/xxx/reload`（或全量 `reload`）；
3. 立即生效，无需重启服务。

> 注意：重载会重新执行 `on_load`，旧实例的 `on_unload` 会被调用；
> 请确保插件不依赖模块级全局状态（重载后是全新模块命名空间）。

## 七、常见问题

- **插件没被加载？** 检查目录下是否同时存在 `plugin.py` 与 `plugin.toml`，以及是否有 `QQPlugin` 子类；加载失败会记录日志（含原因）。
- **命令冲突？** `#帮助` 只显示已启用的命令；冲突命令会跳过并告警，请换名。
- **AI 没调用我的工具？** 检查该插件「启用」与「作为工具」开关是否都开启（**未定义任何 `@ai_tool` 方法的插件，该开关不可开启**）；再优化 `description`（写清用途与参数含义）。
- **插件里能 import 什么？** 框架（`app.modules.qqbot.core.base`）、项目已有依赖（httpx、sqlalchemy、Pillow 等）、标准库均可；
  逻辑多时可拆多文件（辅助模块用**相对导入**，见「四 · 6」）——`qq_plugins/trpg/` 就是这么组织的。
- **插件没生效、命令也没有？** 加载失败会被**静默跳过**（不影响其他插件），后端日志里会有一条
  `插件导入失败: <插件名>`（含原因）。多文件插件的相对导入写错、缺文件、语法错误都会走这条路，
  **先看日志**。也可用管理端「热重载」后看返回结果定位。
