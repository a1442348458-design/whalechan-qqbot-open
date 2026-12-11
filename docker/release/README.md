# WhaleChan 部署指南

NapCat 登录 QQ，负责收发消息。WhaleChan 作为 WebSocket 客户端，主动连接 NapCat，运行命令、插件和 AI。Netlify 反代只用于按需接入 Gemini 和 Pixiv。

```text
QQ ←→ NapCat（WebSocket 服务器）←→ WhaleChan（WebSocket 客户端）
```

先完成 [NapCat 设置](#1-部署-napcat) 或按 [SnowLuma 文档的第三步](https://docs.yuelibot.org/manual/adapters/snowluma/#第三步建一个正向-websocket-服务端) 建立正向 WebSocket（`wsServers`、`Universal`、`array`），再按需完成 [Netlify 反代](#2-可选在自己的-netlify-部署-gemini-和-pixiv-反代)，最后选择安装路线。使用 SnowLuma 时，下文填写 NapCat 地址和 Token 的地方改填 SnowLuma 正向 WebSocket 的地址和 `accessToken`；确保监听地址和端口对 WhaleChan 容器可达。

- [Windows 部署](#windows-部署)适合在自己的 Windows 电脑上启动，使用 Docker Desktop，双击 `start.cmd`。
- [Linux 部署](#linux-部署)适合云服务器或 Linux 主机，使用 Docker Compose，运行 `bash start.sh`。

两个平台使用同一套发布文件。Compose 会自动启动后端、Web 和 Redis，应用数据存入 SQLite。

## 1. 部署 NapCat

NapCat 上游仓库已结束发布，旧安装包或依赖的 QQ 下载链接可能失效。请按社区发行版对应系统的说明安装 NapCat。[上游公告](https://github.com/NapNeko/NapCatQQ) · [社区发行版](https://github.com/XingYunStar/NapCatQQ/releases) · [旧 QQ 下载问题记录](https://github.com/NapNeko/NapCatQQ/issues/1988)

1. 在 NapCat 登录机器人 QQ，再打开 **NapCat WebUI → 网络配置 → 新建 → WebSocket 服务器**。选择 **正向 WebSocket 服务器**（WS Server），由 WhaleChan 主动连接。
2. 启用服务器，端口可用 `3001`，消息上报格式选 `array`，心跳可沿用默认值。按需为这个 WebSocket 服务器设置访问 Token。
3. 记下 WebSocket 地址、端口和 Token。等启动 WhaleChan 时填入。WebUI 的 HTTP 地址和登录口令只用于管理 NapCat。

如果两个容器在同一个 Docker 网络里，地址可以用 `ws://napcat:3001`，将 `napcat` 换成实际服务名。如果 NapCat 在另一台主机，填容器能访问的实际地址和端口，例如 `ws://192.168.1.20:3001`。跨主机优先使用私网或带鉴权的 `wss://`。

## 2. 可选，在自己的 Netlify 部署 Gemini 和 Pixiv 反代

普通 QQ 机器人可直接进入第 3 步。需要用 Gemini 反代或让「我要图图」使用 Pixiv 图源时，部署下面这个独立项目。两项功能共用一个 Netlify 站点地址，可以只配其中一项。

[![Deploy to Netlify](https://www.netlify.com/img/deploy/button.svg)](https://app.netlify.com/start/deploy?repository=https://github.com/a1442348458-design/whalechan-netlify-proxy)

1. 点击按钮，登录 Netlify，授权连接自己的 GitHub，选择团队并创建站点。按钮会从反代仓库创建项目，无需修改构建目录。
2. 给 `PROXY_KEY` 填一个随机字符串并记录下来。它是 Pixiv 反代的入口密钥。如果表单没有显示该字段，到站点的环境变量页面添加 `PROXY_KEY`，确保 Functions 作用域可用，再重新部署。
3. 部署成功后记下站点根地址，例如 `https://your-site.netlify.app`。访问 `https://your-site.netlify.app/health`，若要用 Pixiv，应确认返回 `configured: true`。这只检查站点读到了密钥，实际调用在第 5 步验证。
4. 准备需要的上游凭据。Gemini 使用你自己的 Google API Key；Pixiv 使用你获准使用的 OAuth 客户端 ID、客户端密钥和刷新令牌。后续把这些上游凭据放在 WhaleChan 端。

[反代源码与说明](https://github.com/a1442348458-design/whalechan-netlify-proxy) · [Netlify 部署按钮文档](https://docs.netlify.com/deploy/create-deploys/#deploy-to-netlify-button)

## 3. 安装 WhaleChan

任选下面一条路线。当前离线镜像包支持 x86-64。两套流程都需要从同一发行版本下载部署 ZIP 和镜像包，参考命令中的文件名以实际下载为准。发行页同时提供 SHA-256 校验文件。

### Windows 部署

1. 启动 **Docker Desktop**，确认它使用 Linux 容器模式。
2. 从 [WhaleChan 下载页](https://github.com/a1442348458-design/whalechan-releases/releases) 下载两个文件并解压部署 ZIP。在**镜像包所在目录**打开 PowerShell，运行：

   ```powershell
   docker load -i .\whalechan-images-3.0.0-rc.4.tar.gz
   ```

3. 打开**部署 ZIP 的解压目录**，双击 `start.cmd`。NapCat 跑在同一台 Windows 宿主机且监听 `3001` 时，填 `ws://host.docker.internal:3001`。如果是另一台机器，填第 1 步记下的可达地址。按需填写对应 Token，其他字段可跳过。
4. 等待脚本输出地址和初始密码，打开 `http://127.0.0.1:8080`，用 `admin` 登录。若自定义了后台端口，以脚本输出为准。

### Linux 部署

1. 准备 **Docker Engine 和 Docker Compose**，确认可执行 `docker info` 和 `docker compose version`。
2. 从 [WhaleChan 下载页](https://github.com/a1442348458-design/whalechan-releases/releases) 下载两个文件。在下载目录执行：

   ```bash
   docker load -i whalechan-images-3.0.0-rc.4.tar.gz
   unzip whalechan-3.0.0-rc.4.zip
   cd whalechan-3.0.0-rc.4
   bash start.sh
   ```

3. NapCat 跑在同一台 Linux 宿主机且监听 `3001` 时，填 `ws://napcat-host:3001`，并确认 NapCat 监听 Docker 网络可达的接口。如果是另一台机器，填第 1 步记下的可达地址。按需填写对应 Token，其他字段可跳过。
4. 等待脚本输出地址和初始密码。在 Linux 本机部署时，直接打开脚本输出的地址，用 `admin` 登录。部署在云服务器时，在**你自己的电脑**执行下面的命令，把 `user@server` 换成实际 SSH 登录地址。保持 SSH 打开，再在本机访问 `http://127.0.0.1:8080`，用 `admin` 登录。

   ```bash
   ssh -L 8080:127.0.0.1:8080 user@server
   ```

   如果更改了服务端口，替换命令中 `127.0.0.1:` 后的端口。若本机端口 `8080` 被占用，可以改 `-L` 后的第一个端口，浏览器访问时也使用这个新端口。

### 首次启动说明

首次启动会自动生成管理员密码、实例签名密钥和 Redis 密码，保存到部署目录的 `.env`。已有 `.env` 的实例会复用原配置。后台端口冲突时，修改 `.env` 中的 `WHALECHAN_PORT` 后重新启动。

新版向导在首次部署时要求填写 NapCat 地址。已发行的 `3.0.0-rc.2` 中，先对选填询问回答 `y`，再继续到 NapCat 提示处输入地址。

如果使用已配置为从镜像仓库拉取镜像的发行版，可以跳过 `docker load`。无人值守首次部署时，提前设置环境变量 `MESSAGE_WS_URL`，需要鉴权时也设置 `MESSAGE_WS_ACCESS_TOKEN`，可用 `WHALECHAN_NONINTERACTIVE=1` 关闭交互。给已有实例补配 NapCat 时，在 `.env` 中设置 `QQBOT_ENABLED=true`、`MESSAGE_WS_ENABLED=true`、`MESSAGE_WS_URL` 和所需的 `MESSAGE_WS_ACCESS_TOKEN`，然后按原有 Compose 文件组合重新启动。

## 4. 验证 QQ 能收发消息

1. 在后台查看 QQ 机器人的连接状态。
2. 用另一个 QQ 私聊机器人发送 `#帮助`，或在群里发送 `@机器人 #帮助`。
3. 收到帮助回复后就可以开始使用。遇到问题时，先在解压目录运行 `docker compose ps` 查看服务状态，或运行 `docker compose logs --tail 80 backend` 查看后端日志。

| 现象 | 先检查 |
| --- | --- |
| 启动时报端口占用 | 修改 `.env` 的 `WHALECHAN_PORT`，重新启动 |
| 后台能打开，机器人连不上 | 确认 NapCat 启用了正向 WS 服务器、端口对容器可达，Token 填的是 WS 服务器的 Token |
| 机器人已连接却不回复 | 先私聊发 `#帮助`，再检查群内是否正确 @、插件是否启用以及访问名单 |

## 5. 可选，启用 Gemini 或 Pixiv

这两项可以独立配置，跳过后仍可通过 NapCat 收发 QQ 消息和使用 `#帮助` 等基础命令。

| 想用什么功能 | 配置哪一项 |
| --- | --- |
| 让机器人用 Gemini 理解问题并生成聊天回复 | **Gemini**。需要用 Gemini 做图生图时，还要单独配置支持图片输出的模型。 |
| 发送 `我要图图 <标签>` 时，从 Pixiv 搜索并获取插画 | **Pixiv 图源**。没有配置 Pixiv 时，「我要图图」继续使用默认的 Lolicon 图源。 |

### Gemini

在首次启动向导中选择 Gemini，或登录后台，在 QQ 机器人管理的 AI 配置中新增 API 配置。后台的 API 协议选 **Gemini 原生**，接口地址填自己部署的 Netlify 根地址，模型填写自己的 Google API Key 能使用的模型 ID。填写 Google API Key 后启用该配置并设为首选，点击 **保存并测试**，或给机器人发一条简短对话。图生图使用独立配置，需要时在后台的图生图配置页单独设置支持图片输出的模型。

### Pixiv 图源

「我要图图」已有兼容图源。只有想切到 Pixiv 时才需要这段配置。Docker 发行版使用下面的方法把凭据目录持久挂载到 `/app/env`，让后端刷新令牌后能写回文件。

1. 在发行目录创建 `pixiv-env`，在里面创建 `pixiv.local`。注意文件扩展名是 `.local`。源码部署则将同名文件放在 `backend/env/`。

   ```json
   {
     "proxy_url": "https://your-site.netlify.app",
     "proxy_key": "Netlify 上的 PROXY_KEY",
     "client_id": "你的 Pixiv OAuth 客户端 ID",
     "client_secret": "你的 Pixiv OAuth 客户端密钥",
     "refresh_token": "你的 Pixiv 刷新令牌",
     "expires_at": 0
   }
   ```

2. Docker 部署时，在发行目录新建 `compose.pixiv.yaml`。使用可写目录挂载，便于后端在令牌轮换时原子替换配置文件。

   ```yaml
   services:
     backend:
       volumes:
         - type: bind
           source: ./pixiv-env
           target: /app/env
           bind:
             create_host_path: false
   ```

3. Linux 上如果文件属于当前宿主机用户，先确保容器内的 UID/GID `1000:1000` 能读写。需要时在发行目录运行以下命令。

   ```sh
   sudo chown 1000:1000 pixiv-env pixiv-env/pixiv.local
   sudo chmod 700 pixiv-env
   sudo chmod 600 pixiv-env/pixiv.local
   ```

4. 在发行目录运行 `docker compose -f compose.yaml -f compose.pixiv.yaml up -d --no-build --wait`。如果还使用插件叠加文件或自定义项目名，把原来的参数一并带上。以后重建、升级时继续带上 Pixiv 叠加文件，并单独备份 `pixiv-env`。
5. 在后台确认「我要图图」插件已启用，然后向机器人发送 `我要图图 1 风景` 测试。若提示 Pixiv 鉴权失败，先核对 `PROXY_KEY` 与 OAuth 凭据，再查看后端日志。刷新令牌文件和 `.env` 都含凭据，请单独保管。

## 手动从源码构建并启动

需要能运行 Linux 容器的 Docker 和 Compose。在本目录复制 `.env.example` 为 `.env`，填入 NapCat 的 `MESSAGE_WS_URL`，并为 `SECRET_KEY`、`INITIAL_ADMIN_PASSWORD` 和 `REDIS_PASSWORD` 分别生成独立的值。以下命令按这个顺序输出三项，每次运行生成不同的值。

```sh
docker run --rm python:3.12-slim python -c 'import secrets; print(secrets.token_hex(32)); print("Whale-" + secrets.token_urlsafe(20)); print(secrets.token_hex(32))'
```

```sh
docker compose -f compose.yaml -f compose.build.yaml build
docker compose up -d --no-build --wait
```

打开后台，以 `admin` 和首次设置的口令登录。若端口已占用，在 `.env` 修改 `WHALECHAN_PORT`。SQLite、插件运行数据、上传文件和 Redis 都存于命名卷。可以用 `docker compose stop` 停止服务，再运行相同的启动命令恢复。

可在 `docker compose ps` 查看状态，在 `docker compose logs backend web redis` 查看启动错误。Linux 服务器上的环回入口可以用 SSH 端口转发访问，例如 `ssh -L 8080:127.0.0.1:8080 user@server`。

## 使用已发布的镜像

发行时将 `WHALECHAN_BACKEND_IMAGE` 和 `WHALECHAN_WEB_IMAGE` 指定为镜像仓库中对应的版本标签。手动部署时，取得 `compose.yaml` 和 `.env.example` 并填写同样的实例配置后执行：

```sh
docker compose pull
docker compose up -d --no-build --wait
```

源码开发者可以继续用 `compose.build.yaml` 构建自己的版本。修改前端或后端源码后，重建对应镜像并重新运行 `up`。

## 制作发布包

维护者在源码根目录运行下列命令，生成 Windows 和 Linux 共用的 ZIP 与 SHA-256 文件。替换示例版本号。脚本只打包部署文件与配置模板。

```sh
python docker/release/package_release.py --version 3.0.0-rc.1
```

已发布镜像的版本，给脚本同时传入 `--backend-image` 与 `--web-image`，两者的标签与发布版本一致。使用默认本地标签时，由维护者在 Docker 环境中另外准备镜像包。在源码根目录执行：

```sh
docker build --platform linux/amd64 -f docker/release/backend.Dockerfile -t whalechan-backend:3.0.0-rc.1 .
docker build --platform linux/amd64 -f docker/release/web.Dockerfile -t whalechan-web:3.0.0-rc.1 .
docker pull --platform linux/amd64 redis:7-alpine
docker save -o whalechan-images-3.0.0-rc.1.tar whalechan-backend:3.0.0-rc.1 whalechan-web:3.0.0-rc.1 redis:7-alpine
```

收到本地标签版 ZIP 的用户先运行 `docker load -i whalechan-images-3.0.0-rc.1.tar`，再按快速启动操作。发行前用同一个 ZIP 完成两端的 [实机验收](ACCEPTANCE.md)。

## 备份、恢复和升级

SQLite 和插件运行数据在 `app_data`，上传目录在 `uploads`，Redis 在 `redis_data`。正常停止及重建容器会保留这些命名卷。维护时使用 `docker compose stop` 或普通 `down` 保留卷。

### 备份

先创建本目录的 `backups`，并将它放在只有部署者可访问的位置。在 Linux 可用 `mkdir -m 700 backups`，Windows 需检查目录访问权限。停止接入请求和后端，再停止 Redis，确保 SQLite 与 Redis 的磁盘文件处于停写状态。将示例名称换成唯一的快照名。

```sh
docker compose stop web backend
docker compose stop redis
docker compose -f compose.yaml -f compose.ops.yaml run --rm --no-deps -T maintenance backup before-upgrade
docker compose -f compose.yaml -f compose.ops.yaml run --rm --no-deps -T maintenance verify before-upgrade
```

快照包含三个卷、`instance.env` 和 SHA-256 校验清单。其中环境文件含实例密钥和第三方凭据，和数据库一起私下保存。使用宿主机插件挂载时，将 `plugins` 目录一并单独备份。普通备份完成后，用原配置启动原项目。

### 恢复

在另一份发行版目录放入快照的完整目录 `backups/before-upgrade`，将快照中的 `instance.env` 原样复制为该发行目录的 `.env`，使令牌签名和数据解密继续使用原密钥。恢复前保证旧实例已停止，或之后为新实例选择另一个端口。首次恢复使用新的项目名，避免覆盖现有卷。

```sh
docker compose -p whalechan-recovered pull --policy missing backend web redis
docker compose -p whalechan-recovered -f compose.yaml -f compose.ops.yaml run --rm --no-deps -T maintenance restore before-upgrade
docker compose -p whalechan-recovered up -d --no-build --wait
```

若快照记录的是本地镜像标签，先在恢复机器导入或重建当时版本的镜像，再执行恢复和启动。恢复步骤会先校验快照并拒绝写入已有内容的卷。恢复异常中断时，保留原项目并换一个新的项目名重试。若需恢复自定义插件，复制备份的 `plugins`，并在启动命令中加入 `-f compose.yaml -f compose.plugins.yaml`。以后继续使用恢复时的 `-p` 参数管理该实例。

### 升级与回退

1. 按备份流程停机并验证快照，保留旧版 Compose 文件和镜像引用。
2. 在原目录的 `.env` 修改后端和 Web 的版本标签，保留密钥与项目名。使用镜像仓库时运行 `docker compose pull backend web`。使用离线镜像包时先用 `docker load -i` 导入新版镜像。随后执行 `docker compose up -d --no-build --wait`，离线环境加上 `--pull never`。后端启动时会应用数据库迁移。使用插件挂载的实例继续带上原有 Compose 叠加文件。
3. 验证后台登录、插件配置和上传文件。若升级失败，停止升级实例，按恢复流程用旧版镜像和升级前快照启动新项目。旧版本应搭配升级前的数据快照，避免直接读取已迁移的数据库。

## 从宿主机修改插件

默认使用镜像中的内置插件。想自行增改插件时，先在当前目录建立 `plugins`，再从运行中的后端复制内置插件作为起点：

```sh
mkdir plugins
docker compose cp backend:/app/qq_plugins/. ./plugins
```

将 `.env` 中的 `QQBOT_ENABLED` 设为 `true`，用附加配置启动：

```sh
docker compose -f compose.yaml -f compose.plugins.yaml up -d --no-build --wait
```

此后后端从宿主机的 `plugins` 读取插件，改动可在后台热重载。该目录由部署者维护，随镜像更新核对兼容性。
