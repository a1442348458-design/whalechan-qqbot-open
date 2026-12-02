# 手办化与 Cos 化

在 NapCat（OneBot）群聊或私聊里带一张图片发 `#手办化` 或 `#cos化`，也可以回复只含一张图片的消息后发送命令。机器人先回复「开始生成」，出图后将结果发回原会话。

Agent 也可以调用 `generate_figurine` 和 `generate_cosplay`。在群里 @机器人或直接私聊，附带或引用一张图片，说「把这张图做成手办」或「让真人 Cos 一下这个角色」即可。通用工具 `edit_image` 按自定义描述改图，例如「把背景换成雪山」。工具受插件名单和「作为工具」开关控制。

| 命令 | Agent 工具 | 生成结果 |
| --- | --- | --- |
| `#玩偶化` | `generate_plush` | 毛绒玩偶 |
| `#角色卡` | `generate_character_sheet` | 角色设定图，包括三视图、表情和服装设定 |
| `#像素化` | `generate_pixel_art` | AI 重绘的像素画 |

三个命令同样支持带图或引用一张图片。`#跑团角色卡` 用于查看跑团属性。

[提示词文件](prompts/presets.json)收录了 shskjw 的「手办工坊 Pro」手办化、Cos 化、玩偶化和角色设定预设原文，按 [GNU AGPL v3](prompts/LICENSE) 提供。[原项目预设](https://github.com/shskjw/astrbot_plugin_shoubanhua/blob/d9612aa723ea1b70720c9e05bee234825a2fb8df/_conf_schema.json#L443-L472)

在后台「机器人管理 → 机器人配置 → 图生图 API」中新增、启用和排序配置。首选配置先调用，开启自动切换后，失败时按列表顺序尝试其余已启用的配置。每套 API 单独设置超时，一次任务的 API 请求最多使用 5 分钟。保存后新任务会读取更新后的配置。

后台还未保存图生图配置时，会读取原有环境变量并在表格中显示。首次保存会加密保存沿用的 Key，后续编辑留空即可保留。需要用环境变量提供初始配置时，在 `backend/env/.env.prod` 中填下列参数后重启后端。Docker 部署在 `docker/.env` 中设置同名变量，再重建后端容器。

| 配置 | 用法 |
| --- | --- |
| `QQBOT_IMAGE_EDIT_PROVIDER` | `gemini` 调用 `generateContent`，`openai` 调用 `/images/edits`，`seedream` 调用火山方舟 `/images/generations`，`cloudflare` 调用 Workers AI。默认 `gemini`。 |
| `QQBOT_IMAGE_EDIT_BASE_URL` | 留空使用官方地址。自定义时填 API 根地址，Gemini 通常以 `/v1beta` 结尾，OpenAI 兼容服务通常以 `/v1` 结尾，火山方舟以 `/api/v3` 结尾。 |
| `QQBOT_IMAGE_EDIT_MODEL` | 服务商提供的、支持输入图片并输出图片的模型 ID。 |
| `QQBOT_IMAGE_EDIT_API_KEY` | 图生图服务的 API Key。 |
| `QQBOT_IMAGE_EDIT_TIMEOUT` | 模型请求超时秒数，默认 90，范围 5–180。 |

Gemini 格式读取 `inlineData` 图片。OpenAI 格式以 multipart 上传一张 JPEG 并读取 `data[0].b64_json`，兼容服务需支持该请求和响应格式。QQ 原图和发回的结果图单张上限均为 5 MB。

使用火山方舟时，先在控制台开通目标模型，再将 `QQBOT_IMAGE_EDIT_PROVIDER` 设为 `seedream`。Seedream 5.5 的模型 ID 为 `doubao-seedream-5-5-261028`。插件以 Base64 数据 URI 传入参考图并请求单张 1K 图片。

Cloudflare Workers AI 选用 FLUX.2 [klein] 4B，后台表单填写 Workers AI 的账户 ID 和 API 令牌。使用环境变量时，模型 ID 填 `@cf/black-forest-labs/flux-2-klein-4b`，API 根地址填 `https://api.cloudflare.com/client/v4/accounts/<账户 ID>`。上传前会等比缩小参考图以符合模型的尺寸限制。
