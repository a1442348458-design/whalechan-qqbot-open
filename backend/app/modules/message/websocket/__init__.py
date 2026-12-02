"""消息模块 - WebSocket 客户端子模块。

分层结构（单向依赖）：
- message.py  统一消息模型（内部领域模型）
- schema.py   外部协议 / HTTP 接口的 Pydantic 模型
- adapter.py  协议适配：JSON ↔ 统一消息
- client.py   连接层：连接、重连、静默检测、收发原始数据
- handler.py  分发层：按消息类型分发到处理器
- service.py  编排层：生命周期 + 接收/发送流程编排
- crud.py     数据访问层
- model.py    ORM 数据表
- controller.py  HTTP 管理接口
"""
