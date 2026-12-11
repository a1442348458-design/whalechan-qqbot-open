# 第三方声明与素材核查

这份清单记录发布前已找到的来源和许可证据。标为待确认的文件需要在首次公开分发前取得相应授权、替换或从发布内容中移出。

| 范围 | 来源、授权与状态 |
| --- | --- |
| FastapiAdmin 基础代码 | 上游以 MIT 发布。本仓库保留 [版权声明和许可正文](LICENSE)。[上游许可证](https://github.com/fastapiadmin/FastapiAdmin/blob/master/LICENSE) |
| QQ 重新扫码辅助工具 | `zxing-cpp` 是识别 SnowLuma 二维码的本机可选依赖，按 [Apache-2.0](https://github.com/zxing-cpp/zxing-cpp/blob/master/LICENSE) 发布。部署 ZIP 和离线镜像不捆绑该依赖，也不包含 NapCat、SnowLuma 或 QQ 客户端二进制。 |
| `image_transform/prompts/presets.json` | 含 shskjw 的手办工坊 Pro 提示词原文。仓库已有 [AGPL v3 正文](backend/qq_plugins/image_transform/prompts/LICENSE)和[来源说明](backend/qq_plugins/image_transform/README.md)。保留声明，并在确定发布方式前核对插件集成和网络服务的授权义务。[上游许可证](https://github.com/shskjw/astrbot_plugin_shoubanhua/blob/d9612aa723ea1b70720c9e05bee234825a2fb8df/LICENSE) |
| `petpet/data/**` | 插件标注来源为 Dituon/petpet 6.2。上游程序和独立模板仓库都可查。帧图、角色素材、模板配置需按实际来源逐项核对，状态为待确认。[Petpet](https://github.com/Dituon/petpet) · [模板仓库](https://github.com/Dituon/petpet-templates) |
| MiSans Bold | Petpet 与 Whale Says 各有一份字体。小米公开许可允许按条款使用字体，并限制再分发字体软件。公开包须排除这两份字体文件，或取得明确允许再分发的授权。替换时同时验证中文帮助图和插件图片。[MiSans 官方许可](https://hyperos.mi.com/font/en/download/) |
| Aller Bold、Handel Gothic | 位于 `backend/qq_plugins/petpet/data/fonts/`。尚未找到与仓库内字体文件对应的再分发许可，首版需替换或排除。 |
| Noto Sans CJK | 公开部署的后端镜像通过 Debian 的 `fonts-noto-cjk` 安装，保留包内许可证和版权声明。作为不随公开包分发的 MiSans 等字体的替代。[SIL Open Font License](https://github.com/notofonts/noto-cjk/blob/main/Sans/LICENSE) |
| `tarot/cards/` | 本地下载脚本指向 TarotCards 的 Rider–Waite–Smith 牌组，上游将该牌图标为公有领域。保留原始来源，并核对仓库中的文件与该牌组的一致性。[上游牌组及来源](https://github.com/mixvlad/TarotCards#rider-waite-tarot-deck) |
| Emoji Kitchen 索引 | `data.ekbf` 的[本地说明](backend/qq_plugins/emoji_kitchen/data/README.md)指向 arnav-kr 的 Go 包。上游项目标注 AGPL-3.0。索引的版本、数据许可和运行时从 Google 获取的图片分别待核对。[上游项目](https://github.com/arnav-kr/emoji-kitchen) |
| `backend/data/ip2region/ip2region_v4.xdb` | 核对实际数据库版本及哈希，并依据上游针对 XDB 数据的条款确认分发范围。[上游许可证](https://github.com/lionsoul2014/ip2region/blob/master/LICENSE.md) |
| 测试头像、品牌和界面素材 | Petpet 测试头像、WhaleChan 表情和品牌图、后台插画、文档截图的来源及公开授权待确认。测试头像可改用合成样例。 |
| 预打包的 Swagger UI 与 ReDoc | 核对本地静态文件对应的上游版本，随发布物提供该版本要求的许可证和声明。[Swagger UI](https://github.com/swagger-api/swagger-ui) · [ReDoc](https://github.com/Redocly/redoc) |

依赖锁文件记录应用依赖的版本。发布镜像、前端包或其他预构建产物时，还应检查实际打包的依赖和素材，附带它们要求的许可正文与版权声明。
