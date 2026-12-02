# WhaleChan 后端 · 本地部署脚本说明

> 这些脚本用于在 **本地 Windows 电脑** 上运行 WhaleChan QQ 机器人后端。
> 数据库（MySQL）和缓存（Redis）使用远程服务器 `203.0.113.10`，不在本地安装。

---

## 快速开始

| 你要做什么 | 双击哪个文件 |
|-----------|-------------|
| 启动后端（有窗口，看日志） | `start.bat` |
| 启动后端（无窗口，后台运行） | `start-hidden.vbs` |
| 停止后端 | `stop.bat` |
| 更新项目后重新部署 | `update.bat` |
| 注册开机自启（登录自动启动） | `install-autostart-manual.bat`（右键以管理员身份运行） |
| 取消开机自启 | `uninstall-autostart.bat` |

---

## 文件详解

### `start.bat` — 前台启动
- 弹出黑色命令行窗口，显示实时日志
- 关闭窗口 = 停止服务
- 适合开发调试或查看启动报错

### `start-hidden.vbs` — 后台静默启动（推荐日常使用）
- 双击后**没有任何窗口弹出**，后端在后台运行
- 由 `wscript.exe` 托管，关终端、息屏都不影响
- 登录自启计划任务也调用这个脚本
- 如果启动失败，会弹出提示框

### `stop.bat` / `stop.ps1` — 停止后端
- 查找并停止所有运行中的 WhaleChan 后端 `python.exe` / `pythonw.exe` 进程
- 双击 `stop.bat` 即可

### `update.bat` + `update.py` — 一键更新部署
- 自动完成：停止旧进程 → 构建前端 → 复制 dist → 启动新后端
- 前端构建需要 `npm`，如果 `node_modules` 缺失会自动 `npm install`
- 运行时间约 10~20 秒，取决于构建速度

### `install-autostart-manual.bat` — 注册开机自启
- **必须右键「以管理员身份运行」**
- 注册 Windows 计划任务 `WhaleChanBackend`（登录时自动启动）
- 同时设置电源选项：插电时不睡眠、不休眠、硬盘不关闭
- 注册完成后立即启动一次后端

### `uninstall-autostart.bat` — 取消开机自启
- 删除计划任务 `WhaleChanBackend`
- 双击即可，无需管理员权限

### `install-autostart.ps1` — PowerShell 注册脚本（备用）
- 与 `install-autostart-manual.bat` 功能相同
- 如遇 bat 执行异常，可尝试右键「使用 PowerShell 运行」此文件
- 编码为 UTF-8 with BOM（PowerShell 5.1 中文不乱码）

### `WhaleChanBackend.xml` — 计划任务定义
- 由 `install-autostart-manual.bat` 调用，不应手动修改

---

## 常见问题

**Q: 双击 VBS 没反应，后端也没启动？**
> 检查 `backend\.venv\Scripts\pythonw.exe` 是否存在。若存在仍无反应，尝试用 `start.bat` 前台启动看报错。

**Q: 访问 `http://127.0.0.1:8001/` 显示拒绝连接？**
> 后端尚未启动或启动失败。先确认 `start.bat` 能正常运行，再排查 VBS 问题。

**Q: 开机自启注册时报 `Access is denied`？**
> 权限不足。**右键 → 以管理员身份运行** `install-autostart-manual.bat`。

**Q: 更新项目后页面还是旧的？**
> 运行 `update.bat`，它会重新构建前端并更新静态文件。

**Q: 电脑息屏后程序停了？**
> 运行 `install-autostart-manual.bat` 时会自动设置「插电时不睡眠、不休眠」。如仍有问题，检查 Windows 电源计划设置。

---

## 管理面板

后端启动后，浏览器访问：

```
http://127.0.0.1:8001/
```

API 文档：`http://127.0.0.1:8001/api/v1/docs`
