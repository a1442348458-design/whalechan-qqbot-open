# Windows 与 Linux 实机验收

在独立的 Windows 11 x64 和 Ubuntu x64 环境上分别执行。Windows 使用 Docker Desktop 的 Linux 容器引擎。Linux 使用 Docker Engine 和 Compose v2。两台机器使用同一份 ZIP，记录系统版本、Docker 与 Compose 版本、ZIP 的 SHA-256，以及两个应用镜像的版本或摘要。

## 安装与启动

- [ ] 从空目录解压发布包。用 Windows 的 `Get-FileHash -Algorithm SHA256` 或 Linux 的 `sha256sum` 验证 ZIP。
- [ ] 使用仓库镜像时，验证目标网络可拉取后端、Web 和 Redis。使用离线镜像包时，先用 `docker load -i` 导入全部镜像，再验证解压目录中的标签都能查到。
- [ ] 使用独立的验收实例。在 `.env.example` 增加 `COMPOSE_PROJECT_NAME=whalechan-acceptance`，并按需要修改 `WHALECHAN_PORT`。Windows 双击 `start.cmd`，Linux 执行 `bash start.sh`。确认 NapCat 地址留空或填写无效值时会重新提示，填入正向 WebSocket 地址后可以继续。记录从启动命令到后台就绪的耗时。
- [ ] 使用首次生成的口令登录后台。验证页面刷新、API、健康状态 SSE 与已认证的聊天 WebSocket。试一次端口占用，确认能看到诊断，释放端口后可以重试。

## 数据持久化与 NapCat

- [ ] 上传一张 PNG 并记下访问地址。在后台写入一项可识别的插件配置。执行普通 `docker compose down` 后再次启动，确认管理员仍可登录、插件配置仍在、图片内容一致，并确认三个命名卷仍属于原项目。
- [ ] 按 README 配置 NapCat。Windows 验证 `host.docker.internal`，Linux 验证 `napcat-host`。检查后台连接状态，并用另一个 QQ 发 `#帮助` 确认可收到回复。日志截图中的凭据和 QQ 号应脱敏。

## 备份、恢复与升级

- [ ] 按 README 停止写入并备份。验证校验清单后，把完整快照恢复到另一个项目名的空卷，确认原管理员和上传文件可用。尝试在恢复后的卷再次执行恢复，确认非空卷会被拒绝。
- [ ] 准备两个实际可用的版本标签，保留旧镜像和升级前快照。将原实例升级到新版，确认服务健康、旧账号可登录、插件配置与上传文件保留。
- [ ] 停掉升级后的验收实例，用旧镜像和升级前快照启动一个独立恢复项目，确认回退可用。

记录每项通过、失败或待验证，以及可复现的错误和用时。两个平台分别完成这些项目后，再将该版本作为正式发布包。
