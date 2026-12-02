# WhaleChan 开发指南

WhaleChan 是一个「FastAPI 管理后台 + QQ 机器人（NapCat/OneBot）」的一体项目，插件化架构。
本文是给新加入的开发者（或 AI agent）的**总入口**：目录在哪、文件怎么放、分层标准、关键约定与坑。

> 插件（`backend/qq_plugins/`）开发请读配套技能 **`qqbot-plugin-development`**。

## 1. 项目根目录

```
Whale-Chan-QQbot/
├── backend/                 # Python 后端（FastAPI）
│   ├── app/
│   │   ├── modules/         # 内置功能模块（一个功能子域一个目录）
│   │   ├── core/            # 框架基础设施（base_crud/base_model/base_schema/database 等）
│   │   ├── api/v1/routers.py  # 路由总表（显式注册各模块 Router）
│   │   └── alembic/         # 数据库迁移
│   ├── qq_plugins/          # QQ 机器人插件（热加载，见 qqbot-plugin-development）
│   ├── sql/                 # 种子数据（菜单 sys_menu.json / 任务 task_cornjob_node.json 等）
│   ├── tests/               # pytest 测试
│   ├── env/                 # .env.dev / .env.example（真实密钥已 gitignore）
│   └── pyproject.toml       # 依赖（uv 管理）
├── frontend/web/            # 前端（Vue3 + Element-Plus + Vite）
│   └── src/
│       ├── views/           # 页面（module_xxx/ 按域分组）
│       ├── api/             # API 封装（module_xxx/ 按域分组）
│       ├── components/      # 通用组件（FaSearchBar/FaTable/FaDialog 等）
│       └── hooks/           # useTable 等组合式函数
└── .agents/skills/       # 项目专属技能（随仓库入库，团队/agent 共用）
```

## 2. 后端模块分层（一个功能 = 一个目录）

参考 `app/modules/system/`（12 个子模块）。每个功能子域一个目录，内部固定 5 个文件：

```
app/modules/<domain>/<feature>/
├── controller.py   # APIRouter，只做参数解析 + 调 service + 返回（薄路由）
├── schema.py       # Pydantic 模型（请求/响应/查询参数）
├── service.py      # 业务逻辑编排（事务、加密、缓存）
├── crud.py         # 数据访问（继承 CRUDBase）
└── model.py        # SQLAlchemy ORM 表（继承 ModelMixin）
```

**规则**：
- 路由要薄、service 持有业务逻辑、crud 只做增删改查（复用 `app/core/base_crud.py` 的 `CRUDBase`）；
- 模型继承 `ModelMixin`（自带 id/uuid/时间戳/软删除），`__tablename__` 用小写下划线；
- 响应统一走 `app/common/response.py` 的 `SuccessResponse` / `ResponseSchema`；
- 权限用 `AuthPermission([...])` + `Security`；错误码用 `app/common/enums.py` 的 `RET`。
- 现有域：`system`（权限/字典/日志…）、`monitor`（缓存/健康/在线/服务器/**错误日志**）、
  `task`（定时任务/节点）、`qqbot`（QQ 机器人，见 §3）、`message`（WebSocket 消息层）。

### 路由注册

在 `app/api/v1/routers.py` 的 `DOMAIN_CONTROLLERS` 里注册：

```python
"/qqbot": [BotRouter, PluginRouter, SubscriptionRouter, AccessRouter, EmojiRouter, TrpgRouter],
```

前端 URL 前缀即 `/api/v1/{domain}/{path}`。
⚠️ **路由发现只在启动时执行**（`app/core/discover.py`），新增/改动的模块**必须重启后端**才生效，否则静默 404。

## 3. QQ 机器人模块结构（app/modules/qqbot/）

```
qqbot/
├── core/            # 框架核心（非页面）：
│                    #   base（插件基座 / 装饰器 / 上下文）、loader（插件加载器，支持多文件插件）、
│                    #   ai_chat（LangChain 引擎 + 人格/提示词分层）、service（QqBotService 单例）、
│                    #   join_review（入群审核：被拉进群时私聊通知主人，处理同意/拒绝命令）、
│                    #   history（ChatHistoryBuffer：群聊上下文缓冲，供 AI 主动冒泡）、
│                    #   constants（SYSTEM_AUTH）、help_image（帮助图渲染）、
│                    #   whale_theme（鲸鱼娘视觉主题：海洋渐变/鲸鱼/波浪/配色，帮助图与日报卡片共用）、
│                    #   assets（主题素材）
├── bot/             # 机器人管理页：机器人配置（名字/QQ/主人/AI 配置/人格预设）→ BotRouter
├── plugin/          # 插件列表页：开关/热重载/卸载/作为工具/名单 → PluginRouter
├── subscription/    # 定时订阅页：订阅管理 + 执行；含「群报表自动订阅」（全群 日报/周报 自动创建）→ SubscriptionRouter
├── access/          # 系统黑名单页：插件名单 + 全局拉黑 → AccessRouter
├── emoji/           # 表情包页：上传图片 + 配置含义（读写插件目录 emojis.json）→ EmojiRouter
├── group_report/    # 群日报数据层（无页面）：群消息记录存储 + 日报/周报生成（插件见 qq_plugins/group_report）
└── trpg/            # TRPG 跑团数据层 + 管理接口：剧本/会话/角色卡三表（插件见 qq_plugins/trpg）→ TrpgRouter
```

- **依赖方向**：子模块 service 依赖 `core`（拿插件注册表/AI 引擎/命令执行）；
  `core.service` 只反向依赖子模块的**数据层**（crud）与 `access` 的名单判定——严格单向，避免循环导入。
- 插件开发见 `qqbot-plugin-development` 技能。

### 消息链路（消息处理流程）

```
收到消息（非自己发送）
  ├─ 全局黑名单命中 → 静默忽略
  ├─ 插件消息观察（on_message，只读不接管，先于后续所有处理）
  │     └─ 如 group_report 插件：报告数据优先取 NapCat 历史接口（可回溯），本地记录兜底（受插件黑白名单约束）
  ├─ 以 # 开头 → 命令路由（#帮助 / 插件命令）
  ├─ 命中「帮助/help/菜单」→ 帮助图
  ├─ 首个词命中插件关键词 → 关键词触发（如表情名/pet）
  ├─ 插件消息兜底（on_fallback，按加载顺序，黑白名单由框架统一校验）
  │     └─ 如 ai_auto_reply 插件：群聊普通消息按概率触发 AI 自动回复（返回 True 即接管）
  │     └─ 如 trpg 插件：群内在跑团会话中时把消息交给 AI DM 推进剧情（返回 True 即接管）
  └─ 其他文本 → AI 聊天
       ├─ 群聊：@机器人 或 主人QQ → 必触发
       └─ 私聊：直接触发（LangChain Agent 调用插件 tools）
```

> 概率自动回复已抽离为 `qq_plugins/ai_auto_reply/` 插件（经 `on_fallback` 钩子），
> 由插件「启用」开关 + 黑/白名单控制生效范围；`auto_reply_probability` 数值由插件读取
> （配置页可调，默认 5%，0 = 关闭；插件侧有 10 秒 TTL 缓存）。
>
> 群日报（`group_report` v1.2.0）：触发成功先**回执**「开始生成」（防用户重复发送）；
> 同一群、同类报表 **`RESULT_CACHE_TTL`（300 秒）内重复触发直接复用上一次结果**（节流）；
> 订阅等程序化调用（虚拟消息 `message_id=0`）不回执。
>
> **入群审核（`core/join_review.py`）**：另注册 `notice` / `request` 事件（不走消息命令链路）。
> 机器人被拉进群（`notice.group_increase`，`user_id == self_id`）或收到群邀请
> （`request.group.invite`，带 `flag`）时，私聊 `owner_qq` 发送审核消息；主人回复
> `#同意进群 <群号>` / `#拒绝进群 <群号>` / `#待审群`（仅私聊、仅主人）决定去留。
> 主人本人邀请时直接放行；已入群场景拒绝会调用 `set_group_leave` 退群。

## 4. 消息 WebSocket 层（app/modules/message/websocket/）

连接 NapCat/OneBot 11 服务端（`ws://...?access_token=...`），封装收发：

- `service.py` 提供发送：`send_text` / `send_image` / `send_reply` / `send_segments` /
  `send_forward`（合并转发）、`get_group_member_info`、`get_group_msg_history`（拉群历史消息，见下）、
  `get_group_list`（机器人加入的全部群，供订阅自动配置等场景）、`get_group_info` / `get_stranger_info`
  （入群审核取群名与邀请人昵称）、`set_group_add_request` / `set_group_leave`（同意/拒绝群邀请、退群）；
- **发送必须指定目标**（`group_id` 或 `user_id` 二选一），服务端不支持无目标直发；
- 发送图片值需带 `base64://` 前缀；合并转发走 `send_group_forward_msg`/`send_private_forward_msg`。
- **群历史消息（NapCat 扩展接口）**：`get_group_msg_history` 可回溯拉取历史（v4.18 实测，单次
  `count` 可达数千条、深度取决于客户端本地缓存）。**向前翻页配方**：取当前最早一条的
  `message_seq` 作为锚点并带 `reverse_order=True`（不带则原地返回最新窗口）；每页结果
  含锚点消息本身，需按 `message_id` 去重；页内时间升序排列。调用链：
  `QqBotService.fetch_group_msg_history()`（宿主能力，已入 BotHost 协议）。
- ⚠️ **action 响应走「快速通道」（2026-10-12 修复，重要）**：`_on_raw` 中 action 响应
  **直接唤醒等待者、不经过业务消息队列**。业务队列由处理器串行消费（dispatch 内联 await），
  若响应与业务消息共用该队列，处理器内等待响应会被自己堵死——「处理器等响应、响应等
  处理器结束」死锁：所有动作超时（但消息实际已发出）、队列被卡住导致后续消息延迟。
  **改动本模块时切勿把响应重新放回队列**；回归测试：`tests/test_message_websocket.py::TestActionResponseFastPath`。

## 5. AI 聊天与提示词分层

引擎在 `core/ai_chat.py`（LangChain agent）：`tool_provider` 收集**所有启用插件**的 `@ai_tool` +
框架内置工具（`show_help` 等，不受插件开关约束）。

**最终系统提示词 = 可编辑人格 + 硬编码能力引导**（`_resolve_persona`）：

| 部分 | 来源 | 谁可改 |
|------|------|--------|
| 人格 | ① `qqbot_persona` 表当前启用记录 → ② 旧字段 `qqbot_ai_config.system_prompt` → ③ 代码常量 `DEFAULT_SYSTEM_PROMPT` | 管理员（后台「机器人管理 → 人格」） |
| 能力引导 | 代码常量 `_TOOL_USAGE_HINT`，追加在人格之后 | **只能改代码**；不进后台、不展示给用户 |

- 能力引导用来写**「什么时候该用某个能力」的倾向**（如「有按情绪发 AI 表情包的能力，合适才发、
  不是每条都发」），与人格分离——用户换人格也照样生效。
- `{bot_name}` 占位符在 `_resolve_persona` 里替换。

⚠️ **改 `DEFAULT_SYSTEM_PROMPT` 必须同步数据库**：`_ensure_default_persona()` 只在人格表**为空**时插入，
已存在的记录不会被更新。需另写脚本更新已有 `qqbot_persona` 记录（用「prompt 与旧模板精确匹配」
判断是否被用户编辑过，避免覆盖用户自定义）。

**人格提示词设计原则（用户实测确立，改人格必读）**：
- **只写性格内核，不写行为剧本**：梗（干饭/摸鱼/炸毛）写成内在倾向而非固定台词，否则 AI 机械复读桥段；
- 显式写入「别把任何一句话复读成口头禅」（含自己的梗）；
- 自称固定（本项目用「本鱼」），**不要用角色分类词**（会被 AI 拿去当自我介绍）；
- **不写环境/元设定**（不写"住在 QQ 群""某公司的拟人化身"）——否则被问身份时上演「背人设卡」；
- 必须写「**别背设定**」：被问「你是谁」随口答一句即可；不主动交代「我是 AI」，被认真追问再大方承认；
- 活人感关键词：有情绪就表达、不感兴趣可敷衍、会困会饿会偷懒、「你不是客服」。

**记忆与上下文**：
- AI 的 LangGraph 记忆**只含「与 AI 的对话」**，不含群聊闲聊 → 主动冒泡必须靠
  `core/history.py` 的 `ChatHistoryBuffer` 注入最近 N 条聊天记录，否则答非所问；
- 命令及关键词调用由 `core/service.py` 统一收集实际发送的回复，另存有界会话缓冲，后续 AI 注入最近 10 次调用；
  独立于 `context_message_count`，无需插件适配或额外模型请求。图片只记录发送事实，不臆测内容；跨会话发送不带入来源会话。
- 相关配置（`qqbot_ai_config` 表）：`context_message_count`（默认 20，0=关闭）、`ai_timeout`（默认 180 秒）、
  `auto_reply_probability`（默认 0.05，0=关闭）。

## 6. 定时任务与「内置函数型」处理器

调度器：`app/core/ap_scheduler.py`（APScheduler）。任务节点的 `func` 字段有两种形态：

| 形态 | 执行方式 | 是否受 `SCHEDULER_ALLOW_CODE_EXEC` 限制 |
|------|---------|--------------------------------------|
| `builtin:<模块名>[.<函数名>]` | 走白名单注册表**直接调用，不经 exec** | **否**（✅ 推荐） |
| 其它内容（用户提交的代码块） | `exec` = 给所有能创建任务的人**服务器代码执行权限** | 是（默认**关闭**，关闭时执行入口直接失败并写执行日志） |

**新增内置处理器**：在 `app/modules/task/cronjob/node/handlers/` 下新建模块（模块名即
`builtin:<模块名>` 里的模块名），参考 `handlers/log_cleanup.py`。
安全约束（`resolve_builtin_handler` 强制）：处理函数**必须在本模块内定义**，或在该模块的
`HANDLERS = {名称: 函数}` 中显式声明；否则拒绝加载——防止 `from os import system` 之类变成
绕过开关的任意执行入口。

**节点自愈**：启动时对「标记启用但不在调度器里」的节点做恢复，**恢复前先做可调度性判定**
（`describe_schedulability`）；不可调度的**跳过并只记 warning**，不再刷 error 日志。

**迁移历史任务**：老的代码块型预置任务在安全加固后会失效（日志报
`服务端已禁用代码块执行…`），把 `func` 改成 `builtin:xxx` 即恢复。记得**同时改种子文件**
`backend/sql/task_cornjob_node.json`，否则重新初始化会退回旧形态。
（节点 1「日志保留清理」就是这么修的：`builtin:log_cleanup.cleanup_logs`。）

## 7. 错误日志收集（监控管理 → 错误日志）

位置：`app/modules/monitor/error_log/`（model/schema/crud/service/controller + `collector.py`），
表 `sys_error_log`，后台页面 `module_monitor/error_log`。

**机制**：给 loguru 注册一个 **ERROR 级别 sink**，后端运行期间所有 `logger.error()` /
`logger.exception()`（HTTP 未捕获异常、插件/定时任务后台报错、数据库异常等）都会异步落库，
**不需要改任何业务代码**。

**必须遵守的 3 条实现约束**（踩过坑）：
1. sink 必须 **`enqueue=False`**：`enqueue=True` 走序列化队列，`record["exception"].traceback`
   不可序列化 → **异常类型还在、堆栈变空**。用 `enqueue=False` 在调用线程同步把堆栈格式化成字符串，
   再跨线程投递纯数据，堆栈完整保留。
2. 落库失败必须**静默**（否则 `logger.error` 递归进 sink，死循环）。
3. 收集器在 lifespan **数据库就绪后立即注册**，要早于调度器等会报错的初始化步骤，
   否则**启动期报错收不到**。

## 8. 前端页面规范

- 页面在 `frontend/web/src/views/module_<域>/<页面>/index.vue`；API 在 `src/api/module_<域>/*.ts`；
- 路由由后端 `sys_menu` 动态驱动，`component_path` 指向 `module_<域>/<页面>/index`；
- **列表页标准范式**：`FaSearchBar`（搜索表单）+ `FaTable` + `FaTableHeader` + `useTable`（分页）；
- 客户端筛选（无服务端分页）用 `useTableColumns`；操作列用 `ElButton link` 文字按钮 + `v-hasPerm` 权限指令；
- `request` 是 Axios 实例，取业务数据用 `res.data.data`；非 GET 成功由拦截器统一弹提示，页面勿重复提示；
- Element Plus 组件/unplugin 自动按需导入，`computed`/`ref` 等 Vue API 自动导入，无需手动 import；
- **筛选栏默认展开**：`FaSearchBar` 的 `defaultExpanded` 默认已是 `true`（所有列表页进页面即展开，
  字段多时用户手动「收起」）；**需要默认收起的新页面要显式写 `:default-expanded="false"`**；
- **`FaDialog` 的 `form-mode="detail"`**：底部按钮必须真正关闭弹窗（`visible = false` / `close()`），
  只 `emit('close')` 会出现「点确定对话框不关」；
- **长表单页**：根容器 `fa-full-height` 撑满视口但**需加 `overflow-y: auto`**，否则内容溢出被裁切、底部按钮不可见。

## 9. 数据库与迁移

- 用户库为 **MySQL**（`DATABASE_NAME=miaomiao_bot`）；测试用 sqlite；
- **dev 环境自动迁移**：启动时 `InitializeData().init_db()` 检测模型变更自动生成并应用 Alembic 迁移，
  只生成 `CREATE TABLE`/`ADD COLUMN`，不做破坏性操作；
- **菜单增量补种**：`sys_menu` 表非空时按 `route_path > permission > name` 逐层比对，
  只补缺失菜单、补齐空图标，不覆盖用户手工修改；
- 新页面需在 `backend/sql/sys_menu.json` 种子加菜单（含 `icon`，用 `ri:xxx` 图标名）。

### ⚠️ 新增字段的默认值约定（重要坑）

**Alembic 加列不带 default 时，已有行会被填「类型默认值」**（int→0、float→0.0、str→`''`），
**而不是 model 里的 Python `default=`**——曾导致新加的配置字段在旧行上全变 0。

- **约定：新增配置字段一律同时写 Python `default=` 与 `server_default=...`**；
- ⚠️ **float 列的 `server_default` 必须写 SQL 文本**：`server_default=text("'180'")`。
  MySQL 反射回来是**带引号**的 `"'180'"`，而 alembic 的 MySQL 方言**只对整型列去引号**；
  float 写普通字符串（`"180"` / `"180.0"`）会**永远判定有差异** → dev 自动迁移**每次启动生成一个
  迁移文件** → 触发 reload → 无限重启。
- **自检口诀**：改完 model 跑一次
  `compare_metadata(MigrationContext.configure(conn, opts={"compare_server_default": True, ...}), MappedBase.metadata)`，
  **diff 必须为 0**，否则 dev 自动迁移会持续产出迁移文件。

## 10. 权限与约定

- 权限标识：`module_qqbot:bot:query`（查）/ `module_qqbot:bot:update`（改），超管不受限；
- 后台落库用 `SYSTEM_AUTH`（`app/modules/qqbot/core/constants.py`，id=0 不过滤数据权限）；
- 分页上限：后端 `PaginationQueryParam.page_size ≤ 100`，前端单次请求不得超过 100；
- 令牌加密：`app/utils/crypto_util.py` 的 `CryptoUtil.encrypt/decrypt_or_keep`。

## 11. 测试与验证

- 测试放 `backend/tests/`，pytest + httpx（`test_client`/`auth_headers` fixture 见 conftest）；
- 服务生命周期类测试先 `await async_engine.dispose()` 丢弃旧连接，避免 sqlite 跨事件循环报错；
- 插件由加载器以唯一命名空间导入，测试内**勿用 `isinstance` 对比静态导入的插件类**（用鸭子类型）；
- 前端类型检查：`cd frontend/web && pnpm ts:check`；后端静态检查：`ruff check app/`；
- 涉及**消息服务**的改动，必须用「注入消息帧 → 走真实处理器链路」验证（脚本直连调用不会暴露
  「处理器内等待响应」这类队列问题）。

## 12. 关键坑（务必记住）

1. **自动重载**：dev 已开启 uvicorn `--reload`（watchfiles），改后端代码保存即生效；`qq_plugins/` 除外（插件走热重载按钮）。
2. **`reload_excludes` 必须传绝对路径**：`main.py` 里用 `Path(__file__).resolve().parent` 拼接。
   uvicorn 的 FileFilter 拿 watchfiles 返回的**绝对路径**做父目录比较，**相对路径永远匹配不上 →
   排除静默失效**。已排除：`qq_plugins` / `tests` / `logs` / `static` / `app/alembic/versions`
   （最后一项用于掐断「自动迁移生成文件 → 触发 reload → 再生成」的无限重启链）。
   ⚠️ 改完必须**完全重启后端**（reloader 只在启动时读一次该配置，代码编辑触发的只是 worker 重载）。
3. **发送图片/GIF 超时**：NapCat 上传耗时可能 >10s，发送超时已放宽到 30s。
4. **LangChain 参数名**：`@ai_tool` 方法参数避免 `args`/`kwargs`（见插件规范）。
5. **消息 client 异步连接**：`MessageWebSocketService.start()` 返回后需等 `client.connected` 才可发消息。
6. **plain_text**：统一消息的 `plain_text` 只拼 text 段、自动忽略 @ 段；目标解析需从 `message.message` 的 at 段取。
7. **时间口径（全项目通用）**：`created_time` 等 ModelMixin 时间字段存 **UTC 挂钟**（`datetime.now(UTC)`
   直存，MySQL DATETIME 不存时区；实测本地 10:33 → 库中 02:33）。按「本地自然日」查询必须**先换算再比较**，
   参考 `group_report/service.py` 的 `local_range_to_utc()` / `utc_to_local()`。
   （NapCat 历史接口的 `time` 是 unix 秒，本身无时区问题。）
8. **插件多文件**：加载器已支持包式导入 + 相对导入（见 `qqbot-plugin-development` §2.3）；
   插件加载失败会被**静默跳过**，表现为「命令不注册、帮助图里没有」——先查后端日志有无 `插件导入失败`。
9. **调度器代码块**：`SCHEDULER_ALLOW_CODE_EXEC` 默认 `false`，代码块型任务会执行失败；
   新任务一律用 `builtin:<模块名>.<函数名>`（见 §6）。
10. **A 股配色**：金融/涨跌可视化遵循中国习惯（涨红跌绿），币种用 ¥。
