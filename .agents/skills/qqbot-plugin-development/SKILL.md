---
name: qqbot-plugin-development
description: 在 WhaleChan 的 backend/qq_plugins/ 中创建、修改或排查 QQ 机器人插件。涵盖 plugin.toml、命令与 AI 工具、消息钩子、多文件加载、帮助图、黑白名单及热重载。
metadata:
  author: WhaleChan
  version: "1.1.0"
---

# QQ 机器人插件开发

开发本仓库的 QQ 机器人插件时使用。文中的 backend/、qq_plugins/ 和 tests/ 等路径分别以项目根目录或 backend/ 为基准；先对照实际文件确认。

详细约定保存在 [开发规范](references/guide.md)，按当前任务阅读相关章节：

- 新建插件、元数据与多文件组织：阅读详细规范第 1–3 节。
- 命令、AI 工具、关键词和消息钩子：阅读第 4 节；特别留意返回值是否代表接管消息。
- 上下文、图片和合并转发：阅读第 5–7 节。
- 权限、资源、热重载及测试：阅读第 8–9 节。
- 涉及机器人核心、管理页面或迁移时，同时阅读 [WhaleChan 开发指南](../whale-chan-development-guide/SKILL.md)。

详细规范来自项目既有开发经验；接口签名、配置和运行状态以当前源码为准。历史操作记录不代表对部署、重启或数据库写入的授权。
