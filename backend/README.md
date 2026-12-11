# WhaleChan - 后端

基于 FastAPI 框架构建的企业级后端架构，为前端 Vue3 管理系统提供完整的 API 服务支持。

> **与仓库根文档的关系**：项目总览、一键前后端启动、演示账号、Docker 部署、架构图与默认端口等请以 [根目录 README.md](../README.md) 为准；**本文档**侧重 `backend/` 目录结构、迁移命令与后端开发约定。

## 技术栈

| 技术 | 版本 | 说明 |
|------|------|------|
| FastAPI | 0.138.2 | 现代 Web 框架 |
| SQLAlchemy | 2.0.51 | ORM 框架 |
| Alembic | 1.18.4 | 数据库迁移工具 |
| Pydantic | 2.12.5+ | 数据验证与序列化 |
| APScheduler | 3.11.0 | 定时任务调度 |
| redis-py | 7.1.0 | 缓存与会话存储 |
| Uvicorn | 0.49.0 | ASGI 服务器 |
| Python | 3.12+ | 运行环境 |

## 项目结构

```txt
backend/
├── app/                     # 项目核心代码
│   ├── alembic/             # 数据库迁移管理
│   ├── api/                 # 路由装配层（routers.py 按域分组聚合各模块路由）
│   ├── modules/             # 业务模块层（按业务域竖切）
│   │   ├── system/          #   系统管理
│   │   ├── monitor/         #   系统监控
│   │   ├── task/            #   定时任务（cronjob）+ 存储传输（storage）
│   │   ├── generator/       #   代码生成
│   │   ├── ai/              #   AI 功能
│   │   └── common/          #   文件上传 / 公共能力
│   ├── common/              # 公共组件（常量、枚举、响应封装）
│   ├── config/              # 项目配置文件
│   ├── core/                # 核心模块（数据库、中间件、安全）
│   ├── plugin/              # 插件模块（二开目录）
│   ├── scripts/             # 初始化脚本和数据
│   └── utils/               # 工具类（验证码、文件上传等）
├── env/                     # 环境配置文件
├── logs/                    # 日志输出目录
├── sql/                     # SQL 初始化脚本
├── static/                  # 静态资源文件
├── main.py                  # CLI 入口（run 启动 / revision 生成迁移 / upgrade 应用迁移）
├── alembic.ini              # Alembic 迁移配置
├── requirements.txt         # Python 依赖包
└── pyproject.toml           # 项目配置（uv / ruff）
```

### 模块分层

每个业务模块采用统一的分层结构：

```txt
modules/<模块>/<子域>/
├── controller.py    # 控制器 - HTTP 请求处理
├── service.py       # 服务层 - 业务逻辑处理
├── crud.py          # 数据层 - 数据库操作
├── model.py         # ORM 模型 - 数据库表定义
├── schema.py        # Pydantic 模型 - 数据验证
└── param.py         # 参数模型 - 请求参数
```

分包理念（按业务竖切 vs 按技术层次分包）见根目录 [README](../README.md)。

## 快速开始

### 环境要求

- **Python**: 3.12+
- **数据库**: MySQL 8.0+ / PostgreSQL 13+ / SQLite 3.x（连接串在 `env/.env.dev`）
- **Redis**: 与 `.env.dev` 中配置一致

### 第一次在本机跑起来

按 [项目快速启动](../README.md#本地启动) 配置 SQLite、Redis、实例密钥和首次管理员口令。首次启动会自动建表、标记迁移版本并导入基础数据。已有用户的实例在启动时会保留现有账号。

### 接入 SnowLuma

SnowLuma 和 NapCat 都可作为 OneBot 11 协议端。WhaleChan 复用现有的正向 WebSocket 客户端，不需要安装月璃的 SnowLuma 插件，也无需新增接入类型。

1. 在 SnowLuma 登录机器人 QQ，打开 **OneBot 网络配置**，新增并启用正向 WebSocket 服务端（`wsServers`，不是 `wsClients`）。
2. 角色选 `Universal`（同时收事件、发动作），消息格式选 `array`（字段名可能是 `messageFormat` 或 `messagePostFormat`），路径填 `/`，端口示例为 `8095`。同机裸进程可监听 `127.0.0.1`。详见 [SnowLuma 服务端配置](https://docs.yuelibot.org/manual/adapters/snowluma/#第三步建一个正向-websocket-服务端)。
3. 本地开发修改后端 `env/.env.dev`，Docker 部署修改部署目录的 `.env`：

   ```dotenv
   QQBOT_ENABLED=true
   MESSAGE_TRANSPORT=onebot
   MESSAGE_WS_ENABLED=true
   MESSAGE_WS_URL=ws://127.0.0.1:8095/
   MESSAGE_WS_ACCESS_TOKEN=
   ```

   把 SnowLuma 此服务端的 `accessToken` 填入 `MESSAGE_WS_ACCESS_TOKEN`，未设令牌才留空。不要填 SnowLuma 管理面板的密码、地址或端口。若 WhaleChan 在 Docker 内，`127.0.0.1` 指容器自己：请改用容器可达的地址（例如 Docker Desktop 的 `ws://host.docker.internal:8095/`），并确认 SnowLuma 监听在 Docker 可访问的接口上。不要将未鉴权的 OneBot 端口暴露到公网。
4. 重启 WhaleChan 后端；用 Docker 部署时按原 Compose 配置重新启动并应用环境变量。确认后台已连接，再用另一个 QQ 私聊发送 `#帮助`；群聊可用 `@机器人 #帮助` 测试。

私聊和群聊基础消息走 OneBot 11。群历史、合并转发和部分插件使用的扩展动作，不保证与 NapCat 的参数、返回结果和行为完全一致。

### 接入 QQ 官方机器人

在后端环境文件或 Docker 部署的 `.env` 中配置下列变量。每个实例选择一种消息接入方式，默认值 `onebot` 用于 NapCat 或 SnowLuma 等 OneBot 协议端。

```dotenv
MESSAGE_TRANSPORT=qq_official
QQBOT_ENABLED=true
QQBOT_OFFICIAL_APP_ID=你的AppID
QQBOT_OFFICIAL_APP_SECRET=你的AppSecret
QQBOT_OFFICIAL_SANDBOX=false
```

启动后，在 QQ 开放平台的事件订阅中配置公网 HTTPS 回调 `https://你的域名/api/v1/qqbot/official/webhook`，勾选 `C2C_MESSAGE_CREATE` 和 `GROUP_AT_MESSAGE_CREATE`。按应用权限配置调用 OpenAPI 的出口 IP 白名单。使用沙箱接口时将 `QQBOT_OFFICIAL_SANDBOX` 设为 `true`。 [官方 Webhook 文档](https://bot.q.qq.com/wiki/develop/api-v2/dev-prepare/event-emit/webhook.html) · [QQ 开放平台配置](https://github.com/tencent-connect/bot-docs/blob/main/docs/README.md#85-ip白名单配置)

私聊可直接发送 `#帮助`，群里可发 `@机器人 #帮助`。文本和图片复用现有命令、插件和 AI 流程，回复发回当前会话。图片回复支持公网 URL 或 5 MB 以内的 Base64 图片。 [官方消息收发](https://bot.q.qq.com/wiki/develop/api-v2/server-inter/message/overview.html) · [官方富媒体上传](https://bot.q.qq.com/wiki/develop/api-v2/autogen/api/v2_users_user_openid_files.post.html)

官方模式下，机器人状态显示 AppID，消息记录、名单和会话使用按 AppID 和场景生成的稳定数字 ID。切换自 NapCat 时，需按消息记录里的 ID 重新配置相关名单。当前适配范围为私聊及群内 @ 的被动回复。定时主动推送、群历史查询和合并转发由现有 NapCat 接入提供。

### 数据库迁移命令（模型变更时使用）

日常**首次启动不必手动执行**；当你**修改了 ORM 模型**并需用 Alembic 管理结构变更时再使用：

```bash
# 生成迁移文件（模型变更后）
python main.py revision --env=dev
# 应用迁移
python main.py upgrade --env=dev

# 使用 uv 时
uv run main.py revision --env=dev
uv run main.py upgrade --env=dev
```

### 安装依赖与启动服务

```bash
# 推荐使用 uv（与 pyproject.toml 一致）
uv sync --locked --extra sqlite
uv run --no-sync main.py run --env=dev

# 或使用传统 pip / venv
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py run --env=dev
```

### 代码格式化（ruff）

```bash
ruff check
ruff check --fix
ruff check --watch

# 使用 uv 时
uv run ruff check
uv run ruff check --fix
uv run ruff check --watch
```

## 后端约定（日期与序列化）

使用 **Pydantic v2** 与 **PostgreSQL（asyncpg）** 时：ORM 写入需要 Python 原生日期时间，JSON 输出需要可序列化字符串。

- 自定义 `DateStr` / `TimeStr` / `DateTimeStr`（`app/core/validator.py`）使用 **`PlainSerializer(..., when_used='json')`**
- `model_dump(mode='python')` 供 ORM 使用原生类型；JSON / Redis 使用 `model_dump(mode='json')`
- 统一 HTTP 响应见 `app/common/response.py` 中的 **`jsonable_encoder`**
- 写入 Redis 时请使用 **`model_dump(mode='json')`** 再序列化

## QQ 机器人模型切换

在后台「机器人配置 → AI 聊天」添加多套 API（最多 20 套），填写配置名称、协议、模型 ID、地址、令牌及单次请求超时。支持 OpenAI 兼容、Gemini 原生、Anthropic 原生协议；完整 Gemini 请求链接会自动拆分，令牌加密存储。

「设为首选」立即保存切换；添加、编辑、删除及上移/下移后点击底部「保存配置」。单个 API 的「保存并测试」只测试该接口，不借助备用 API 隐藏错误。普通对话、跑团和群日报统一使用同一套配置。

开启自动切换后，请求连接异常、超时、限流、服务错误或空回复会按列表顺序尝试其他已启用 API。失败接口冷却 60 秒后重试；所有接口都在冷却时仅探测最早恢复的一套。总等待时间仍受对应功能的总超时限制。切换发生在模型请求层，不会重放已经完成的插件工具；首选模型、协议、地址或工具开关变化时重置会话记忆。

旧配置自动作为「原有模型配置」保留。不同模型的工具调用、温度参数支持范围不同，可在每套 API 中单独关闭。其他私有协议需要额外适配。

安装更新后的依赖，重启后端自动应用新增字段迁移。回归测试：`python -m unittest discover -s tests -p test_chat_models.py` 与 `python -m unittest discover -s tests -p test_api_failover.py`。

## 错误日志保留

「监控管理 → 错误日志」中的数据库记录默认保留 30 天。后端调度器每天北京时间 03:15 分批删除过期记录，最多删除 50,000 条，超出的积压由后续任务处理。登录日志、操作日志和磁盘日志文件不受影响。

原生部署在后端环境配置中设置 `ERROR_LOG_RETENTION_DAYS` 并重启后端；Docker 部署在 Compose 使用的 `.env` 中设置同名变量，再用 `docker compose up -d` 应用配置。设为 `0` 可关闭自动清理。不用在后台手动创建节点。

## 相关链接

- **FastAPI 官方文档**: [https://fastapi.tiangolo.com/](https://fastapi.tiangolo.com/)
- **SQLAlchemy 文档**: [https://docs.sqlalchemy.org/](https://docs.sqlalchemy.org/)
- **Pydantic 文档**: [https://pydantic-docs.helpmanual.io/](https://pydantic-docs.helpmanual.io/)
