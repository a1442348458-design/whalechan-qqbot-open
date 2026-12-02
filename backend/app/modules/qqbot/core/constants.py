"""QQ 机器人核心常量与共享对象。"""

from app.core.base_schema import AuthSchema, CoreUserSchema

# 后台任务（非 HTTP 请求上下文，如消息回调、定时调度）使用的系统身份：
# id=0 不属于任何真实用户，is_superuser=True 使数据权限过滤直接放行。
SYSTEM_AUTH = AuthSchema(
    user=CoreUserSchema(id=0, username="system", name="系统任务", is_superuser=True),
    permissions=["*:*:*"],
)
