"""日志保留清理内置处理器（内置函数型任务，不经 exec，不受 SCHEDULER_ALLOW_CODE_EXEC 限制）。

供节点任务 ``func = "builtin:log_cleanup.cleanup_logs"`` 引用，等价于历史版本里
调用 ``cleanup_expired_logs`` 的代码块写法。
"""

import asyncio


def cleanup_logs(*args, **kwargs) -> dict:
    """物理清理超过保留天数的操作日志与登录日志。

    参数:
    - kwargs: 可含 ``days``（保留天数，默认 90）。

    返回:
    - dict: 清理统计（days / operation_deleted / login_deleted）。

    说明:
    - 运行在调度器 ThreadPoolExecutor 线程，``asyncio.run`` 就地新建事件循环，
      与请求侧事件循环隔离，安全。
    """
    days = int(kwargs.get("days", 90))
    # 延迟导入：避免 handlers 包在应用启动早期被 import 时拉进 system 模块的依赖链
    from app.modules.system.log.service import cleanup_expired_logs

    return asyncio.run(cleanup_expired_logs(days=days))
