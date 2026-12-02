# Q 版鲸鱼娘日常表情

16 张独立透明 PNG，由内置图像生成工具按同一角色参考逐张绘制。
角色参考：`app/modules/qqbot/core/assets/whale_girl.png`；统一风格参考：本套 `whale_v1_happy.png`。
`manifest.json` 保存中文含义、同义标签和图片校验值；`prompts.json` 保存逐张生成提示词。

2026-10-28 重绘：保持角色服装和配色，按情绪分别采用跳起、侧躺捧腹、抱膝、跪地哭泣、跺脚、歪头挠头、桌前扶额、捂脸偷看、比心、向前拥抱、冲刺挥拳、鞠躬、敬礼、蜷睡、端碗吃饭、抱臂昂头等独立动作，优先保证缩略图轮廓和表情的辨识度。兼容原有文件名与情绪标签。

手动安装时先关闭 `ai_emoji_collect` 的启用及 AI 工具开关，再从 backend 执行：

```powershell
.venv/Scripts/python.exe qq_plugins/ai_emoji/install_pack.py import
```

在后台「表情包」页检查新图和含义可用后，再执行：

```powershell
.venv/Scripts/python.exe qq_plugins/ai_emoji/install_pack.py clean
```

清理只影响 AI 表情包图库，不影响 Petpet 头像模板。旧图及旧配置移入 `backend/data/backups/ai_emoji/`，不再参与发送和后台列表。
