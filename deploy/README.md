# 部署与更新说明

## QQ 掉线后重新扫码

在 Windows 双击项目根目录的 [重新登录QQ.bat](../重新登录QQ.bat)，选择云端 **SnowLuma**、云端 **NapCat** 或本机 **NapCat**。脚本只读取已经显示或由协议端提供的 QQ 登录码，在本机窗口显示，不会注销账号、重启协议端或切换 WhaleChan。

- **SnowLuma**：沿用已有的 SSH 部署密钥和主机指纹。云端容器须已在 QQ 扫码页；脚本识别 QQ 登录小窗口里的登录码。若停在快捷登录页、二维码过期或布局无法识别，点「打开原登录界面」经 SSH 进入 noVNC，在原窗口切到扫码或刷新，再回脚本点「获取二维码」。二维码识别需要本机 `zxing-cpp`：在项目根目录可执行 `uv pip install --python backend/.venv/Scripts/python.exe -r deploy/requirements-qq-login.txt`。缺少组件也可使用 noVNC。
- **NapCat**：点击「获取二维码」后在本机窗口输入 **WebUI 令牌**，不是 OneBot 的访问令牌。如果没有可用二维码，到原 WebUI 的 QQ 登录页刷新。令牌、会话凭据和二维码都不写入文件或日志。

默认使用现有部署的 noVNC 端口 `16081` 和 NapCat WebUI 端口 `6099`，可分别通过 `SNOWLUMA_VNC_PORT`、`NAPCAT_WEBUI_PORT` 修改。SnowLuma Compose 目录可由 `SNOWLUMA_COMPOSE_DIR` 指定（默认 `/opt/whalechan-snowluma`）。云端入口要求主机已记录于 `FA_KNOWN_HOSTS` 或默认 `deploy/known_hosts`，不会添加或绕过主机指纹。需要使用浏览器时请保持扫码窗口打开，以维持本地 SSH 隧道。

## 自建服务器的一键更新（原生 Python 部署）

运行更新脚本前设置 `FA_HOST` 为你的服务器地址。下文使用示例地址。

当前后端直接运行在云服务器 `203.0.113.10:8001`，MySQL、Redis 使用 Docker。
在项目根目录双击 **`更新部署.bat`**，按提示选择 `1` 仅部署前端、`2` 仅部署后端、`3` 前后端一起部署，或 `0` 退出。完成后访问 http://203.0.113.10:8001/ 。

三种部署模式都会用 SHA-256 和服务器文件比对，只压缩并上传有变化的文件。服务器会在发布前再次校验，无变更且服务健康时跳过重启。需要完整上传时可加 `--full-upload`。新迁移文件需先 `git add` 才进入发布清单。

脚本会检查前端类型、使用云端连接地址构建页面，并通过已有 SSH 密钥上传发布文件。服务器备份待替换的代码和生产配置后更新文件、重启后端，并检查首页、MySQL、Redis 和文件哈希。前端构建或文件备份失败时不会停止现有服务。更新失败会恢复原代码、页面和 Python 环境并重新启动。发布流程不生成数据库备份，数据库迁移需要单独处理。

上传前自动清理历史发布，**仅保留最近一次回滚快照**；本次发布验证成功后替换旧快照，不再累计备份。当前运行或回滚依赖的虚拟环境、打开的日志会被保护，但这些旧目录中的多余备份也会清理。仅处理约定发布目录中的时间戳子目录，不删除生产配置、数据库或上传文件。

上传前检查服务器可用磁盘至少 2 GiB，停服前再次确认至少 1 GiB；不足则提前退出。

服务器的 `backend/env/.env.prod`、上传文件、运行数据和 `ai_emoji` 表情库不会被本地文件覆盖。依赖清单有变化时先在独立虚拟环境安装依赖，成功后才停服切换。之后的部署会删除上次由此脚本发布、而本次已移除的代码；历史数据库迁移保留。

仅前端模式只构建和替换 `backend/dist`，备份原页面，保留后端代码、依赖及后端发布记录。仅后端模式跳过前端构建，保留云端页面。页面由后端服务托管，因此三种模式都会短暂重启后端服务并进行健康检查；失败时恢复本次替换的内容。仅前端模式不能与 `--install-deps` 一起使用。

```powershell
# 通过参数直接部署，跳过选择菜单
.\更新部署.bat --frontend-only
.\更新部署.bat --backend-only
.\更新部署.bat --all

# Python 入口默认同时部署前后端
backend\.venv\Scripts\python.exe 更新部署.py

# 只更新前端
backend\.venv\Scripts\python.exe 更新部署.py --frontend-only

# 只更新后端
backend\.venv\Scripts\python.exe 更新部署.py --backend-only

# 只检查云服务器部署条件，不上传、不重启
backend\.venv\Scripts\python.exe 更新部署.py --check

# 构建、打包并检查清单，不连接服务器
backend\.venv\Scripts\python.exe 更新部署.py --dry-run

# 强制重建服务器 Python 依赖环境
backend\.venv\Scripts\python.exe 更新部署.py --install-deps
```

本地需已安装 Git 和 `backend/.venv`，部署前端时还需 Node.js 和前端依赖。即使使用系统 `python 更新部署.py` 启动，也会自动切换到项目虚拟环境；构建前检查 Paramiko，缺少时优先通过 uv、否则通过该虚拟环境的 pip 自动安装，不修改全局 Python。使用 `deploy/fa_deploy` 私钥和**项目内的 `deploy/known_hosts`** 校验服务器主机密钥：首次连接会自动记录并打印 `SHA256:` 指纹，之后每次连接都校验，不受本机 `~/.ssh/known_hosts` 里其它工具的旧记录影响。密钥内容不会打入发布包。

可选环境变量：`FA_HOST`（服务器）、`FA_USER`（默认 root）、`FA_SSH_PORT`（默认 22）、`FA_KEY`（私钥路径）、`FA_REMOTE_DIR`（默认 `/root/Whale-Chan-QQbot`）、`FA_PUBLIC_URL`（后台根地址，默认 `http://服务器:8001`）、`FA_KNOWN_HOSTS`（主机密钥记录文件，默认 `deploy/known_hosts`）。发布包和清单位于本地 `deploy/upload/`，每次服务器备份和日志位于项目同级的 `Whale-Chan-releases/时间戳/`；请保留正在使用的发布目录，其中可能包含当前 Python 虚拟环境。

## 排障：主机密钥不一致（Host key does not match）

报错形如：

```
部署失败：服务器主机密钥和本地记录不一致：203.0.113.10
  本地记录：SHA256:xxxx
  服务器现用：SHA256:yyyy
```

**原因**：服务器重装系统、更换 IP，或重新生成过 SSH 主机密钥，本机记录的旧指纹失效。这是 SSH 的正常防护，不是脚本 bug。

**处理**：确认这台机器确实是你自己的服务器（可用 `ssh-keyscan -t ed25519 203.0.113.10` 看现用指纹，或在云控制台登录服务器执行 `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` 核对），然后：

```powershell
.\更新部署.bat --trust-host-key              # 默认前后端一起部署
.\更新部署.bat --trust-host-key --interactive  # 重新选择部署范围
```

脚本会清掉 `deploy/known_hosts` 里该主机的旧记录，按首次连接重新信任并保存新指纹，随后的连接继续严格校验。

只想让本机其它 SSH 工具（`ssh`/`scp`/`git`）也恢复正常，另外执行一次 `ssh-keygen -R 203.0.113.10`（会先备份为 `known_hosts.old`）即可；部署脚本本身不再读取该文件。

以下内容为历史 Docker 部署方式；当前服务器更新请使用上述根目录入口。

服务器：`203.0.113.10`（Ubuntu 26.04 / Docker 29.9 / Compose v5.6）
项目目录：`/root/Whale-Chan-QQbot`

## 访问地址

| 项目 | 地址 |
| --- | --- |
| 管理后台 | https://203.0.113.10/web/ |
| 健康检查 | https://203.0.113.10/api/v1/monitor/health/check |
| 默认账号 | `super` / `admin` / `user`，密码 `123456`（登录后请立即修改） |

> 使用自签名证书，浏览器首次访问会提示"不安全"，点"继续访问"即可。
> 如需换成正式域名 + 证书：把证书放到 `docker/nginx/ssl/server.pem` / `server.key`，
> 并同步修改 `frontend/web/.env.production` 的 `VITE_APP_WS_ENDPOINT` 后重新构建前端。

## 日常更新（推荐）

在本地项目根目录执行（Git Bash）：

```bash
./deploy/deploy-update.sh          # 更新后端 + 配置（默认，快）
./deploy/deploy-update.sh --web    # 同时重新构建并更新前端
```

Windows 也可以直接双击 `deploy/deploy-update.bat`。

脚本流程：打包源码 → scp 上传 → 服务器解压覆盖 → 重建 backend 镜像 → 只重启 backend
（MySQL / Redis 容器与数据不受影响）→ 输出验证结果。

## 服务器端手动操作

```bash
cd /root/Whale-Chan-QQbot

# 只更新后端
bash deploy/server-update.sh

# 常用排查
cd docker
docker compose ps
docker compose logs --tail 100 backend
docker exec nginx nginx -t
```

## 数据库 / Redis

| 项 | 值 |
| --- | --- |
| MySQL | `203.0.113.10:3306`，库 `miaomiao_bot`，用户 `miaomiao_bot`，密码 `***REMOVED***`（root 同密码） |
| Redis | `203.0.113.10:6379`，密码 `123456`，DB `1` |

```bash
# 进入 MySQL
docker exec -it mysql mysql -uroot -p***REMOVED*** miaomiao_bot

# 备份数据库
docker exec mysql mysqldump -uroot -p***REMOVED*** --default-character-set=utf8mb4 \
  --single-transaction --routines --triggers miaomiao_bot > /root/backup_$(date +%F).sql
```

> ⚠️ 安全提示：MySQL / Redis 端口当前对公网开放（与旧环境保持一致，便于本地开发直连）。
> 若不需外部访问，把 `docker/docker-compose.yaml` 里 mysql / redis 的 ports 改回
> `"127.0.0.1:3306:3306"` / `"127.0.0.1:6379:6379"` 后执行 `docker compose up -d` 即可。

## 排障：敏感数据解密失败

报错形如：

```
app.utils.crypto_util:decrypt - 敏感数据解密失败，可能原因：DATA_ENCRYPTION_KEY/SECRET_KEY 变更或数据损坏
```

**原因**：库里加密字段（当前是 `qqbot_ai_config.api_key`）是用**旧环境的 `SECRET_KEY`**
加密的，与本次部署的 `SECRET_KEY` 不一致，解不开。

**已做的处理**：把旧密钥加入 `docker/.env` 的 `DATA_ENCRYPTION_OLD_KEYS`
（key ring 会依次尝试主密钥 → 旧密钥 → 历史 SHA256），并已把该字段用**新主密钥**重新加密。

**以后再遇到同类问题**（换了 SECRET_KEY 或迁移了库）：

```bash
cd /root/Whale-Chan-QQbot/docker
cp -a .env .env.bak
# 把旧的 SECRET_KEY 值追加到 DATA_ENCRYPTION_OLD_KEYS（多个用英文逗号分隔）
docker compose up -d --no-deps --force-recreate backend
```

验证密钥能否解开某段密文（在 backend 容器内执行）：

```bash
docker exec -it backend python -c "
from app.utils.crypto_util import CryptoUtil
print(CryptoUtil.decrypt('<密文>'))"
```

> 注意：**不要**为了修这个问题直接改 `SECRET_KEY`——那会让所有已签发的登录令牌失效。
> 用 `DATA_ENCRYPTION_OLD_KEYS` 是项目设计的轮换方式，无副作用。

