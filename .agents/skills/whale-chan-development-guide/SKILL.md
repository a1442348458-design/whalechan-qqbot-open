---
name: whale-chan-development-guide
description: WhaleChan 项目的架构与开发约定。用于修改 FastAPI 业务模块、QQ 机器人核心、AI 提示词、定时任务、错误日志、Vue 管理页面或数据库迁移。
metadata:
  author: WhaleChan
  version: "1.1.0"
---

# WhaleChan 开发指南

维护本仓库的后端模块、机器人框架和管理前端时，按任务查阅详细规范。文中的 backend/、frontend/ 等路径均相对项目根目录。

详细约定保存在 [开发规范](references/guide.md)，按当前任务阅读相关章节：

- 后端分层、路由、机器人架构：阅读详细规范第 1–3 节。
- 消息 WebSocket、AI 人格与上下文：阅读第 4–5 节；保留 action 响应快速通道，避免处理器与响应队列互相等待。
- 定时任务、错误日志：阅读第 6–7 节。
- 前端页面、数据库默认值与迁移：阅读第 8–10 节。
- 验证、重载、时间口径等已知问题：阅读第 11–12 节。
- 修改 backend/qq_plugins/ 下的插件时，同时阅读 [QQ 机器人插件开发](../qqbot-plugin-development/SKILL.md)。

详细规范来自项目既有开发经验；接口签名、配置和运行状态以当前源码为准。历史操作记录不代表对部署、重启或数据库写入的授权。
