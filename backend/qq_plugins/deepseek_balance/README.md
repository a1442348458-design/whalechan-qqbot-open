# DeepSeek 余额与消费

- `#deepseek余额 [线路名称或ID]`：复用机器人 AI 线路中的官方 API Key。
- `#deepseek消费 [今天|昨天|一周|3天|本周|本月]`：默认今天；近 N 天包含今天，支持 1–366 天。
- AI 可调用 `query_deepseek_balance` 和 `query_deepseek_usage`。
- `#喂饭`：发送表情包风格的 Q 版大肥鱼端空碗等投喂海报，文案从 `donation.py` 的大白饭话术池随机抽取。支付区独立显示支付宝标识、1 元直充 DeepSeek 及 15 分钟有效期。AI 工具为 `feed_deepseek`，不接受金额参数。
- Agent 可使用内部工具 `query_deepseek_donation_status` 只读查询当前群聊或私聊的最近 5 笔喂饭订单。平台账单按订单号确认支付结果，无法识别付款人的 QQ；启用前发出的订单没有会话记录。

所有用户均可查询，仍遵守插件框架的黑白名单。

在后端实际使用的 `env/.env.dev` 或 `env/.env.prod` 中配置 `DEEPSEEK_PLATFORM_TOKEN`，值为平台登录 Token（可带 `Bearer ` 前缀），配置后重启后端。不要使用 API Key，不要将真实凭据提交到仓库。Token 失效后需更新。

也支持 `backend/data/deepseek_balance/platform_token.enc` 本地凭据文件（优先使用环境配置）；内容使用项目 `CryptoUtil.encrypt` 加密，依赖相同的 `SECRET_KEY`，该目录已加入 Git 忽略。凭据文件更新后无需重启。

消费来源为 `https://platform.deepseek.com/api/v0/usage/by_api_key/cost`，按北京时间整日边界请求，汇总模型费和功能费，显示 6 位小数。统计的是该登录账户全部 API Key，不限于机器人当前线路，也不是发起查询者的个人消费。今天的数据以平台已入账部分为准，同一范围成功结果缓存 60 秒。

这是平台内部接口，未来可能变化；查询失败时会说明原因，不会改用余额差额估算或将失败显示为零消费。

喂饭使用同一登录凭据调用 `POST /api/v1/payments`，与官网桌面端 [充值页面](https://platform.deepseek.com/top_up) 选择支付宝后点击「去支付」一致：`payment_method_type=CMB_UNIONPAY`、`fallback_method_type=ALIPAY`、`currency=CNY`、`amount=1`，将成功响应的 `biz_data.url` 原样编码为二维码。依据为 2026-11-13 官网公开脚本 `719.c0fe77d895.js` 的桌面人民币支付流程。若平台返回 `fallback=true` 或支付宝网页网关地址，停止出图，避免用网页支付链接冒充扫码码。

不调用扣款、capture 或确认支付接口。所有用户均可在当前会话触发；全局每 60 秒最多创建一单，超时不自动重试。收款用途是充值该平台账户，付款人自行扫码确认。本地 SQLite 仅记录订单号与所属会话；付款链接和海报不落盘。海报二维码通过 `qrcode` 在本地原样生成，整数模块尺寸与四模块白色静区保持完整，标识不覆盖二维码。

`data/donation_scene_v3.png` 使用内置 ImageGen，以 `ai_emoji/images/whale_v1_hungry.png` 和 `whale_v1_pout.png` 为角色风格参考，保留蓝发、鳍耳、鲸尾与女仆裙，改为圆脸大头的 Q 版端空碗场景，去掉碗上金额。固定池话术写入对白框；制作提示词见 `data/art-prompt-v3.txt`。运行时不调用图像生成服务。
