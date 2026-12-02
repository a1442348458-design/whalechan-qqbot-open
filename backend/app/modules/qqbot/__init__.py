"""QQ 机器人模块（插件化 + LangChain AI 聊天）。

目录结构（一个页面对应一个子模块，路由由 app/api/v1/routers.py 统一聚合）::

    qqbot/
    ├── core/            # 核心框架：插件基类 / 加载器 / AI 引擎 / 核心服务
    ├── bot/             # 管理页「机器人管理」：状态总览 + AI 聊天配置
    ├── plugin/          # 管理页「插件列表」：插件开关 / 热重载 / 卸载
    ├── subscription/    # 管理页「定时订阅」：订阅管理 + 执行
    ├── access/          # 管理页「系统黑名单」：插件级黑/白名单 + 全局黑名单
    ├── emoji/           # 管理页「表情包」：上传图片 + 配置表情含义（供 AI 智能调用）
    └── group_report/    # 群日报数据层：群消息记录存储（插件见 qq_plugins/group_report）

插件开发者请从 ``core.base`` 导入（QQPlugin / @command / @ai_tool / 上下文）。
"""
