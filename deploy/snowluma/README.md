# 云端独立部署 SnowLuma

适用于同机运行原生 WhaleChan 后端的 AMD64 Linux 云主机。这里单独启动 SnowLuma，不替换或重启 WhaleChan、NapCat。镜像来自 [SnowLuma v2.4.2 归档发布](https://github.com/XingYunStar/snowluma/releases/tag/v2.4.2)，安装脚本先校验发布文件 SHA-256，再导入本地 Docker。

在云端独立目录放置本目录的 `compose.yaml` 和 `install-amd64.sh`，运行 `bash install-amd64.sh`。WebUI、noVNC 和 OneBot WS 在宿主机只绑定环回地址，不开放公网端口。

以现有 SSH 配置建立隧道：

```bash
ssh -N -L 15099:127.0.0.1:15099 -L 16081:127.0.0.1:16081 <部署用户>@<部署主机>
```

- 打开 `http://127.0.0.1:16081/vnc.html` 进入远程桌面并扫码。远程桌面密码在容器首次启动日志中，仅由有权限的管理员查看，不要粘贴到聊天或工单。若扫码的是 NapCat 正在用的同一个 QQ 账号，QQ 可能使旧会话下线；容器本身不会被停掉。
- 登录后打开 `http://127.0.0.1:15099/`，检查 QQ 在线，并启用 OneBot 正向 WebSocket：容器内监听 `0.0.0.0:8095`、路径 `/`、角色 `Universal`、消息格式 `array`，设置访问令牌。宿主机只在 `127.0.0.1:18095` 映射该端口。
- 在确认 SnowLuma 登录且 OneBot 已验证之前，不修改 WhaleChan。切换时先备份生产配置，再更新 `MESSAGE_WS_URL=ws://127.0.0.1:18095/` 和 `MESSAGE_WS_ACCESS_TOKEN`。切换失败时恢复原配置，保留 NapCat 原数据和会话。
