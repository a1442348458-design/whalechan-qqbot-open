---
name: open-source-release
description: 发布 WhaleChan 开源版本：把源码同步到 Gitee/GitHub 公开仓库，构建镜像与部署 ZIP，上传 Releases 下载页并完成校验。涵盖脱敏快照、双平台推送、包命名、冒烟验收与回滚。
metadata:
  author: WhaleChan
  version: "1.0.0"
---

# WhaleChan 开源发布

只有在需要对外发版时使用本 skill：更新公开源码仓库、制作部署包并上传到下载页。日常改动、云端生产部署不在此范围。

详细规范保存在 [发布规范](references/guide.md)，按当前任务阅读：

- 发布物清单与仓库对应关系：第 1 节。
- 发版前检查、变更范围与敏感信息扫描：第 2 节。
- 源码同步到 Gitee/GitHub（克隆快照、脱敏、推送、校验）：第 3 节。
- 构建镜像与部署 ZIP：第 4 节。
- 上传 Releases 与发行说明：第 5 节。
- 发布后验证、文档同步、回滚：第 6–8 节。
- 踩过的坑（文件名乱码、临时目录、版本同名）：第 9 节。

推送公开仓库、上传发行资产、部署云端生产是三种不同授权；执行前先确认当前请求允许哪一步，历史操作记录不代表永久授权。

涉及代码结构、插件或后端约定时，同时阅读 [WhaleChan 开发指南](../whale-chan-development-guide/SKILL.md) 与 [QQ 机器人插件开发](../qqbot-plugin-development/SKILL.md)。
