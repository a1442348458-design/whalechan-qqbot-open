# WhaleChan QQ Bot

[English](README.en.md)

WhaleChan 是可自托管的 QQ 机器人，带 Web 管理后台。它支持命令插件、AI 对话、群管理与定时订阅。后端基于 FastAPI，管理后台使用 Vue 3。

## 获取与使用

| 方式 | 入口 |
| --- | --- |
| 直接安装（推荐） | 从 [GitHub Releases 下载页](https://github.com/a1442348458-design/whalechan-releases/releases) 下载对应版本的部署 ZIP、离线镜像包和 SHA-256 校验文件，按 [Docker 部署指南](docker/release/README.md) 操作。 |
| 基于本仓库自建 | GitHub 上点击 **Use this template**，或用 Gitee 的 Fork 创建自己的仓库。 |
| 改源码开发 | 克隆本仓库，按下面「本地启动」运行。 |

源码同时托管在 [Gitee](https://gitee.com/asdnasda/whalechan-qqbot-open) 和 [GitHub](https://github.com/a1442348458-design/whalechan-qqbot-open)，两边保持同一份代码和版本标签；发行包与校验文件统一放在上面的下载页。

## 部署

NapCat 或 SnowLuma 负责连接 QQ 和收发消息。WhaleChan 通过 OneBot 11 正向 WebSocket 主动连接协议端，负责命令、插件和 AI。

1. 任选一个协议端，启用 **WebSocket 服务器（正向 WS）**，记下地址和 Token。[NapCat 设置](docker/release/README.md#1-部署-napcat) · [SnowLuma 设置](backend/README.md#接入-snowluma)
2. 按需部署 Gemini 和 Pixiv 共用的 Netlify 反代。[可选反代配置](docker/release/README.md#2-可选在自己的-netlify-部署-gemini-和-pixiv-反代)
3. 按系统选择安装流程。[Windows 部署](docker/release/README.md#windows-部署) · [Linux 部署](docker/release/README.md#linux-部署)
4. 登录后台，用另一个 QQ 发送 `#帮助`。[连接验收](docker/release/README.md#4-验证-qq-能收发消息)

[![Deploy to Netlify](https://www.netlify.com/img/deploy/button.svg)](https://app.netlify.com/start/deploy?repository=https://github.com/a1442348458-design/whalechan-netlify-proxy)

## 本地启动

需要 Python 3.12、uv、Node.js 20.19 或更高版本、pnpm 9.15.3，以及 Redis。快速启动使用 SQLite，后端也支持 MySQL 和 PostgreSQL。请在克隆后的项目根目录运行以下步骤。

1. 启动本地 Redis。如果已经有 Redis，直接在下一步填写连接配置。使用 Docker 时，可以运行：

   ```sh
   docker run --rm -p 127.0.0.1:6379:6379 redis:7-alpine
   ```

2. 在新终端配置后端。用下面的命令生成两个随机值，分别填入 `SECRET_KEY` 和 `INITIAL_ADMIN_PASSWORD`。PowerShell 可用 `Copy-Item` 代替 `cp`。

   ```sh
   cd backend
   cp env/.env.example env/.env.dev
   uv run --no-project --python 3.12 python -c "import secrets; print(secrets.token_hex(32)); print('Whale-' + secrets.token_urlsafe(20))"
   ```

   保存 `env/.env.dev` 后启动。首次启动会初始化数据库和管理员。

   ```sh
   uv sync --locked --extra sqlite
   uv run --no-sync main.py run --env=dev
   ```

3. 在另一个终端从项目根目录启动管理后台。

   ```sh
   cd frontend/web
   pnpm install --frozen-lockfile
   pnpm dev
   ```

4. 打开 `http://127.0.0.1:5180`，以 `admin` 和刚设置的 `INITIAL_ADMIN_PASSWORD` 登录。这个配置仅用于首次初始化用户表，后续改密在后台操作。后端默认监听 `127.0.0.1:8001`。需要覆盖前端的本机后端地址时，使用 `frontend/web/.env.development.local`。

## 接入 QQ

两种接入方式选一种。修改 `backend/env/.env.dev` 后重启后端。

- **OneBot 11（NapCat / SnowLuma）** · 在协议端启用正向 WebSocket 服务。后端设置 `QQBOT_ENABLED=true`、`MESSAGE_TRANSPORT=onebot`、`MESSAGE_WS_ENABLED=true`，并填写 `MESSAGE_WS_URL` 和对应的 `MESSAGE_WS_ACCESS_TOKEN`。
- **QQ 官方机器人** · 设置 `QQBOT_ENABLED=true` 和 `MESSAGE_TRANSPORT=qq_official`，提供 AppID 和 AppSecret，并配置公网 HTTPS 回调。官方适配支持私聊和群内 @ 的被动回复。定时主动推送、群历史查询和合并转发使用 NapCat 接入。 [QQ 官方机器人接入](backend/README.md#接入-qq-官方机器人)

连接后，在私聊发送 `#帮助`，或在群里发送 `@机器人 #帮助`。需要 AI 对话时，再配置模型服务。环境模板默认关闭 QQ 自动连接、消息入库和消息日志；启用收集或外部 AI 功能前，请确认部署实例如何处理群聊内容和附件。API Key、机器人令牌和私有连接配置应保存在后端本地环境或部署密钥中，`VITE_*` 配置会进入浏览器构建。

## 开发与部署

- 后端、数据库和模型配置见 [后端文档](backend/README.md)。
- 插件接口与示例见 [QQ 插件开发文档](backend/qq_plugins/README.md)。
- 生产构建前复制 `frontend/web/.env.production.example` 到 `frontend/web/.env.production`，设置实际的 HTTPS 和 WSS 地址，再运行 `pnpm build:prod`。部署时应通过同一站点提供管理页面及 `/api/v1`，或在反向代理中配置相应路由。 [Docker 配置](docker/.env.example)

## 许可证

上游 FastapiAdmin 的 MIT 版权声明保留在 [LICENSE](LICENSE)。第三方提示词、字体、素材和数据的来源及当前授权核查状态见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
