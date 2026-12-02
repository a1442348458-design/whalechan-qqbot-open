import os
from pathlib import Path
from typing import Annotated

import typer
import uvicorn
from alembic import command
from alembic.config import Config
from typer.main import Typer

from app.common.enums import EnvironmentEnum

fastapiadmin_cli: Typer = typer.Typer()
alembic_cfg: Config = Config(file_="alembic.ini")

# 项目根目录（backend/）
_BASE_DIR: Path = Path(__file__).resolve().parent

# dev 重载排除目录——必须是绝对路径：
# uvicorn 的 FileFilter 会把这些值直接与 watchfiles 返回的绝对路径做父目录比较，
# 传相对路径（如 "qq_plugins"）永远匹配不上，排除规则会静默失效
# （曾导致 dev 自动迁移生成迁移文件 → 触发重载 → 每次启动再生成 → 死循环重启）
_RELOAD_EXCLUDES: list[str] = [
    str(_BASE_DIR / "qq_plugins"),  # 插件代码：用管理页「热重载插件」生效，避免整进程重启
    str(_BASE_DIR / "tests"),
    str(_BASE_DIR / "logs"),
    str(_BASE_DIR / "static"),
    str(_BASE_DIR / "app" / "alembic" / "versions"),  # 自动迁移目录：迁移文件生成不得触发重载
]


@fastapiadmin_cli.command(
    name="run",
    help="启动 FastapiAdmin 服务, 运行 python(或uv run) main.py run --env=dev 不加参数默认 dev 环境",
)
def run(
    env: Annotated[EnvironmentEnum, typer.Option("--env", help="运行环境 (dev, prod)")] = EnvironmentEnum.DEV,
) -> None:
    """按指定环境加载配置并启动 Uvicorn（dev 环境 DEBUG=True 自动开启 reload）。

    自动重载（dev）：
    - 修改后端代码保存后进程自动重启，无需手动重启；
    - 排除 ``qq_plugins/``（用插件热重载按钮生效，避免整进程重启）、
      ``tests/``、``logs/``、``static/``（避免日志/上传写入触发无谓的监视开销）
      与自动迁移目录（避免迁移文件生成触发重载循环）；
    - 排除目录以**绝对路径**传入（见 ``_RELOAD_EXCLUDES``）：watchfiles 返回绝对路径，
      相对路径永远匹配不上，排除会静默失效；
    - 依赖 ``watchfiles``（已在项目依赖中）。

    参数:
    - env (EnvironmentEnum): 运行环境，对应 `--env`。

    返回:
    - None
    """
    os.environ["ENVIRONMENT"] = env.value

    from app.utils.banner import worship
    typer.secho(message=f"{worship()}", fg=typer.colors.GREEN)
    from app.config.setting import settings

    if settings.DEBUG:
        # 重载监视器（watchfiles 在重载器进程运行）：文件写入（如日志）的每次变更都会刷 DEBUG 行，静音
        import logging

        logging.getLogger("watchfiles").setLevel(logging.WARNING)

    uvicorn.run(
        app="app:create_app",
        factory=True,
        host=settings.SERVER_HOST,
        port=settings.SERVER_PORT,
        reload=settings.DEBUG,
        reload_excludes=_RELOAD_EXCLUDES if settings.DEBUG else None,
        workers=settings.WORKERS,
        log_config=None,
        timeout_graceful_shutdown=5,
    )


@fastapiadmin_cli.command(
    name="revision",
    help="生成新的 Alembic 迁移脚本, 运行 python(或uv run) main.py revision --env=dev",
)
def revision(
    env: Annotated[EnvironmentEnum, typer.Option("--env", help="运行环境 (dev, prod)")] = EnvironmentEnum.DEV,
    message: Annotated[str, typer.Option("--message", "-m", help="迁移说明（进入迁移文件名 slug）")] = "迁移脚本",
) -> None:
    """使用 Alembic 自动生成迁移脚本（autogenerate）。

    参数:
    - env (EnvironmentEnum): 运行环境，用于加载对应数据库模型元数据。
    - message (str): 迁移说明，写入迁移文件 message 与文件名 slug。

    返回:
    - None
    """
    os.environ["ENVIRONMENT"] = env.value
    command.revision(config=alembic_cfg, autogenerate=True, message=message)
    typer.echo(message="迁移脚本已生成")


@fastapiadmin_cli.command(
    name="upgrade",
    help="应用最新的 Alembic 迁移, 运行 python(或uv run) main.py upgrade --env=dev",
)
def upgrade(
    env: Annotated[EnvironmentEnum, typer.Option("--env", help="运行环境 (dev, prod)")] = EnvironmentEnum.DEV,
) -> None:
    """将数据库升级到 Alembic 最新版本（head）。

    参数:
    - env (EnvironmentEnum): 运行环境。

    返回:
    - None
    """
    os.environ["ENVIRONMENT"] = env.value
    command.upgrade(config=alembic_cfg, revision="head")
    typer.echo(message="所有迁移已应用。")


if __name__ == "__main__":
    fastapiadmin_cli()
