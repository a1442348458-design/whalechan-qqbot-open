# 鲸鱼说

独立插件，默认启用并提供 AI 工具 `send_whale_says(text)`，在无语、吐槽、嘲讽、回怼时由 agent 按语境选用。无需启用 petpet，无需头像或网络请求。

- 直接发送：`鲸鱼说你要不要听听自己在说什么`（无需 `#` 前缀，也不需要空格；加空格仍兼容）。
- petpet 模板：`#表情 鲸鱼说 你要不要听听自己在说什么`，或 `generate_petpet(template="鲸鱼说", text="...")`。
- 台词自动换行、缩小并居中；超过 500 字或无法容纳时提示缩短，不截断、不溢出。建议 5～60 字。
- 新增后在管理端「热重载全部插件」，确保「鲸鱼说」的启用与「作为工具」开关开启；petpet 入口需要同时启用 petpet。

素材源自用户提供的 `deadpan-speechless-oh-whale-whale-meme-memecub.webp`。使用内置 imagegen 清除气泡原字和用户指定的右下角水印；生成提示词要点：仅去除“哦鲸鲸...”并恢复空白气泡；去除右下角“知乎 @爱莉小跟班”并补全头发和衣服，保留人物、构图、边框。素材保存于 `data/blank.png`，petpet 副本为 `../petpet/data/whale_says/0.png`。字体沿用项目 MiSans-Bold。
