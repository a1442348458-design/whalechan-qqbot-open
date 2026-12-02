"""QQ 机器人插件加载器：扫描目录、动态加载 / 卸载 / 热重载、维护运行时注册表。

目录规范（插件目录默认为 ``backend/qq_plugins/``，可在配置中修改）::

    qq_plugins/
    └── weather/                # 插件目录（目录名默认即插件名）
        ├── plugin.toml         # 元数据（name/title/version/description/默认状态）
        └── plugin.py           # 实现（定义 QQPlugin 子类；单文件自包含）

热加载实现说明：
- 每次加载以唯一模块命名空间（``qq_plugin_{name}_{随机后缀}``）导入，
  卸载时清理 ``sys.modules`` 中对应条目——修改插件代码后调用重载即可生效，无需重启服务；
- 插件目录被删除 → 重载后被卸载；新增目录 → 重载后被加载。

模块级函数（``resolve_plugin_dir`` / ``scan_disk_plugins`` 等）不依赖管理器实例，
供「访问名单校验」等其他子模块复用。
"""

import importlib.util
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

from app.config import path_conf
from app.config.setting import settings
from app.core.logger import logger

from .base import (
    AiToolSpec,
    BotHost,
    CommandSpec,
    PluginContext,
    PluginMeta,
    QQPlugin,
    collect_ai_tool_methods,
    collect_command_methods,
)

PLUGIN_ENTRY = "plugin.py"
PLUGIN_META_FILE = "plugin.toml"


def resolve_plugin_dir() -> Path:
    """解析插件目录（配置相对路径基于项目根目录；供核心服务与名单校验等复用）"""
    plugin_dir = Path(settings.QQBOT_PLUGIN_DIR or "qq_plugins")
    if not plugin_dir.is_absolute():
        plugin_dir = path_conf.BASE_DIR / plugin_dir
    return plugin_dir.resolve()


def discover_plugin_dirs(plugin_dir: Path) -> list[Path]:
    """发现有效插件目录（含 plugin.py 与 plugin.toml，排除下划线前缀）"""
    if not plugin_dir.exists():
        return []
    result = []
    for path in sorted(plugin_dir.iterdir()):
        if not path.is_dir() or path.name.startswith((".", "_")):
            continue
        if not (path / PLUGIN_ENTRY).exists() or not (path / PLUGIN_META_FILE).exists():
            continue
        result.append(path)
    return result


def read_plugin_meta(source_dir: Path) -> PluginMeta:
    """读取 plugin.toml（缺失字段使用默认值；name 缺省为目录名）"""
    with open(source_dir / PLUGIN_META_FILE, "rb") as f:
        raw: dict[str, Any] = tomllib.load(f)
    section = raw.get("plugin", raw) or {}
    return PluginMeta(
        name=str(section.get("name") or source_dir.name),
        title=str(section.get("title") or ""),
        version=str(section.get("version") or "1.0.0"),
        description=str(section.get("description") or ""),
        help_text=str(section.get("help") or ""),
        author=str(section.get("author") or ""),
        default_enabled=bool(section.get("enabled", True)),
        default_as_tool=bool(section.get("as_tool", True)),
        show_in_help=bool(section.get("show_in_help", True)),
        help_priority=int(section.get("help_priority", 0)),
    )


def scan_disk_plugins(plugin_dir: Path) -> list[tuple[PluginMeta, Path]]:
    """扫描磁盘上的全部插件目录（含已加载与已卸载的）；元数据读取失败的目录跳过。"""
    result: list[tuple[PluginMeta, Path]] = []
    for source_dir in discover_plugin_dirs(plugin_dir):
        try:
            result.append((read_plugin_meta(source_dir), source_dir))
        except Exception as e:
            logger.warning("插件元数据读取失败（跳过）: {} | {}", source_dir.name, e)
    return result


@dataclass
class LoadedPlugin:
    """已加载插件的运行时记录"""

    meta: PluginMeta
    module_name: str                                    # 动态导入的模块命名空间（卸载时清理）
    source_dir: Path                                    # 插件目录
    instance: QQPlugin                                  # 插件实例
    commands: dict[str, Callable] = field(default_factory=dict)      # 命令名 -> bound method
    command_specs: dict[str, CommandSpec] = field(default_factory=dict)
    tools: dict[str, tuple[AiToolSpec, Callable]] = field(default_factory=dict)  # 工具名 -> (声明, 方法)
    keywords: dict[str, str] = field(default_factory=dict)          # 关键词 -> 描述（触发关键词）
    enabled: bool = True                                # 是否启用（停用后：不响应命令、不作为 AI 工具）
    as_tool: bool = True                                # 是否可被 AI 作为工具调用

    @property
    def display_title(self) -> str:
        return self.meta.title or self.meta.name


class PluginManager:
    """插件管理器：负责插件的发现、加载、卸载与注册表维护。"""

    def __init__(self, plugin_dir: Path, host: BotHost) -> None:
        self.plugin_dir = plugin_dir
        self._host = host
        self._plugins: dict[str, LoadedPlugin] = {}
        self._command_index: dict[str, str] = {}        # 命令名 -> 插件名（全局唯一）
        self._keyword_index: dict[str, str] = {}        # 关键词 -> 插件名（全局唯一）

    # ================================================= #
    # ******************* 加载 / 卸载 ****************** #
    # ================================================= #

    async def load_all(self, state_provider: Callable[[str], tuple[bool, bool] | None] | None = None) -> list[str]:
        """扫描插件目录并加载全部插件。

        Args:
            state_provider: 返回插件持久化状态的回调 ``name -> (enabled, as_tool) | None``；
                None 表示无持久化记录，使用 plugin.toml 的默认状态。

        Returns:
            成功加载的插件名列表。
        """
        self.plugin_dir.mkdir(parents=True, exist_ok=True)
        loaded_names: list[str] = []
        for source_dir in self._discover():
            state = state_provider(source_dir.name) if state_provider else None
            loaded = await self._load_plugin(source_dir, state)
            if loaded is not None:
                loaded_names.append(loaded.meta.name)
        return loaded_names

    async def unload_plugin(self, name: str) -> bool:
        """卸载指定插件：回调生命周期、清理命令索引与模块命名空间。"""
        loaded = self._plugins.pop(name, None)
        if loaded is None:
            return False
        try:
            await loaded.instance.on_unload()
        except Exception as e:
            logger.warning("插件 on_unload 回调异常: {} | {}", name, e)
        for cmd in loaded.commands:
            if self._command_index.get(cmd) == name:
                self._command_index.pop(cmd, None)
        for kw in loaded.keywords:
            if self._keyword_index.get(kw) == name:
                self._keyword_index.pop(kw, None)
        self._purge_module(loaded.module_name)
        logger.info("插件已卸载: {}", name)
        return True

    async def reload_plugin(self, name: str, state_provider: Callable[[str], tuple[bool, bool] | None] | None = None) -> bool:
        """热重载单个插件（修改 plugin.py 后调用即可生效）。"""
        old = self._plugins.get(name)
        if old is None:
            return False
        state = state_provider(name) if state_provider else (old.enabled, old.as_tool)
        source_dir = old.source_dir
        await self.unload_plugin(name)
        loaded = await self._load_plugin(source_dir, state)
        return loaded is not None

    async def reload_all(self, state_provider: Callable[[str], tuple[bool, bool] | None] | None = None) -> dict[str, Any]:
        """全量重扫目录：新增的插件被加载、已删除的插件被卸载、修改的插件被重载。"""
        unloaded = list(self._plugins.keys())
        for name in unloaded:
            await self.unload_plugin(name)
        loaded = await self.load_all(state_provider)
        logger.info("插件全量重载完成: 卸载 {} 个, 加载 {} 个", len(unloaded), len(loaded))
        return {"unloaded": unloaded, "loaded": loaded, "total": len(self._plugins)}

    async def load_plugin_by_name(self, name: str, state_provider: Callable[[str], tuple[bool, bool] | None] | None = None) -> bool:
        """按名称加载磁盘上的插件（用于「已卸载」插件的单独恢复）。

        已加载时直接返回 True；磁盘上找不到同名插件或加载失败返回 False。
        """
        if name in self._plugins:
            return True
        for meta, source_dir in self.list_disk_plugins():
            if meta.name == name:
                state = state_provider(name) if state_provider else None
                return await self._load_plugin(source_dir, state) is not None
        return False

    def list_disk_plugins(self) -> list[tuple[PluginMeta, Path]]:
        """扫描磁盘上的全部插件目录（含已加载与已卸载的）；元数据读取失败的目录跳过。"""
        return scan_disk_plugins(self.plugin_dir)

    async def _load_plugin(self, source_dir: Path, state: tuple[bool, bool] | None) -> LoadedPlugin | None:
        """加载单个插件；任何失败都只记录日志并返回 None（不影响其他插件）。"""
        try:
            meta = read_plugin_meta(source_dir)
        except Exception as e:
            logger.error("插件元数据读取失败: {} | {}", source_dir.name, e)
            return None

        if meta.name in self._plugins:
            logger.warning(
                "插件名冲突: {} 已被目录 {} 使用，跳过 {}",
                meta.name,
                self._plugins[meta.name].source_dir.name,
                source_dir.name,
            )
            return None

        module_name = f"qq_plugin_{meta.name}_{uuid4().hex[:8]}"
        try:
            module = self._import_module(source_dir, module_name)
            plugin_cls = self._find_plugin_class(module)
        except Exception as e:
            logger.exception("插件导入失败: {} | {}", meta.name, e)
            self._purge_module(module_name)
            return None

        if plugin_cls is None:
            logger.error("插件 {} 未找到 QQPlugin 子类（plugin.py 需定义插件类）", meta.name)
            self._purge_module(module_name)
            return None

        context = PluginContext(host=self._host, plugin_dir=source_dir, plugin_name=meta.name)
        try:
            instance: QQPlugin = plugin_cls(meta, context)
            await instance.on_load()
        except Exception as e:
            logger.exception("插件初始化失败: {} | {}", meta.name, e)
            self._purge_module(module_name)
            return None

        commands = collect_command_methods(instance)
        tools = collect_ai_tool_methods(instance)

        # 命令全局唯一：冲突时保留先注册者并告警（不影响插件其他能力）
        command_specs: dict[str, CommandSpec] = {}
        for cmd_name, method in list(commands.items()):
            existing = self._command_index.get(cmd_name)
            if existing is not None:
                logger.warning("命令冲突: #{} 已被插件 {} 注册，跳过插件 {} 的该命令", cmd_name, existing, meta.name)
                commands.pop(cmd_name, None)
                continue
            spec = getattr(method, "__qq_command__", None)
            if spec is not None:
                command_specs[cmd_name] = spec

        # 关键词触发（get_keywords 由插件覆写；异常时忽略，不影响插件加载）
        try:
            raw_keywords = instance.get_keywords() or {}
        except Exception as e:
            logger.warning("插件关键词收集失败: {} | {}", meta.name, e)
            raw_keywords = {}
        keyword_map: dict[str, str] = {}
        for kw, desc in raw_keywords.items():
            kw = str(kw).strip()
            if not kw:
                continue
            existing = self._keyword_index.get(kw)
            if existing is not None:
                logger.warning("关键词冲突: 「{}」已被插件 {} 注册，跳过插件 {} 的该关键词", kw, existing, meta.name)
                continue
            keyword_map[kw] = str(desc or kw)

        enabled, as_tool = state if state is not None else (meta.default_enabled, meta.default_as_tool)
        loaded = LoadedPlugin(
            meta=meta,
            module_name=module_name,
            source_dir=source_dir,
            instance=instance,
            commands=commands,
            command_specs=command_specs,
            tools=tools,
            keywords=keyword_map,
            enabled=enabled,
            as_tool=as_tool,
        )

        self._plugins[meta.name] = loaded
        for cmd_name in commands:
            self._command_index[cmd_name] = meta.name
        for kw in keyword_map:
            self._keyword_index[kw] = meta.name
        logger.info(
            "插件已加载: {} ({}) | 命令 {} 个 | 关键词 {} 个 | AI 工具 {} 个 | 启用={} 作为工具={}",
            meta.name,
            loaded.display_title,
            len(commands),
            len(keyword_map),
            len(tools),
            enabled,
            as_tool,
        )
        return loaded

    # ================================================= #
    # ******************* 查询 / 状态 ****************** #
    # ================================================= #

    def get(self, name: str) -> LoadedPlugin | None:
        return self._plugins.get(name)

    def list_plugins(self) -> list[LoadedPlugin]:
        return sorted(self._plugins.values(), key=lambda p: p.meta.name)

    def find_command(self, command_name: str) -> tuple[LoadedPlugin, Callable] | None:
        """按命令名查找启用的插件处理器"""
        plugin_name = self._command_index.get(command_name)
        if plugin_name is None:
            return None
        plugin = self._plugins.get(plugin_name)
        if plugin is None or not plugin.enabled:
            return None
        method = plugin.commands.get(command_name)
        if method is None:
            return None
        return plugin, method

    def find_keyword(self, word: str) -> tuple[LoadedPlugin, str] | None:
        """按关键词查找启用的插件：返回 (插件, 命中的关键词)；未命中返回 None。

        关键词触发入口（service 层在命令路由之后、AI 之前调用）：
        优先匹配完整首词；仅显式声明在 keyword_prefixes 中的关键词支持与参数连写。
        返回实际命中的关键词，调用方据此截取参数并调用 ``on_keyword``。
        """
        plugin_name = self._keyword_index.get(word)
        if plugin_name is None:
            for keyword in sorted(self._keyword_index, key=len, reverse=True):
                plugin = self._plugins.get(self._keyword_index[keyword])
                if (plugin and plugin.enabled and word.startswith(keyword)
                        and keyword in getattr(plugin.instance, "keyword_prefixes", ())):
                    return plugin, keyword
            return None
        plugin = self._plugins.get(plugin_name)
        if plugin is None or not plugin.enabled:
            return None
        return plugin, word

    def collect_enabled_tools(self) -> list[tuple[LoadedPlugin, str, Callable, AiToolSpec]]:
        """收集全部「已启用且允许作为工具」插件提供的 AI 工具。

        Returns:
            ``[(插件, 工具名, 方法, 声明), ...]``
        """
        result: list[tuple[LoadedPlugin, str, Callable, AiToolSpec]] = []
        for plugin in self.list_plugins():
            if not plugin.enabled or not plugin.as_tool:
                continue
            for tool_name, (spec, method) in plugin.tools.items():
                result.append((plugin, tool_name, method, spec))
        return result

    def set_enabled(self, name: str, enabled: bool) -> bool:
        """更新内存中的启用状态（持久化由 service 层负责）"""
        plugin = self._plugins.get(name)
        if plugin is None:
            return False
        plugin.enabled = enabled
        return True

    def set_as_tool(self, name: str, as_tool: bool) -> bool:
        """更新内存中的「是否可作为 AI 工具」状态（持久化由 service 层负责）"""
        plugin = self._plugins.get(name)
        if plugin is None:
            return False
        plugin.as_tool = as_tool
        return True

    @property
    def command_count(self) -> int:
        return len(self._command_index)

    # ================================================= #
    # ******************* 内部工具 ********************* #
    # ================================================= #

    def _discover(self) -> list[Path]:
        """发现有效插件目录（含 plugin.py 与 plugin.toml，排除下划线前缀）"""
        return discover_plugin_dirs(self.plugin_dir)

    @staticmethod
    def _import_module(source_dir: Path, module_name: str) -> ModuleType:
        """以唯一命名空间动态导入 plugin.py。

        以「包」形式加载（``submodule_search_locations`` 指向插件目录），使插件可按需
        拆分为多文件（如 ``dice.py`` / ``prompts.py``）并用相对导入 ``from .dice import xxx``：
        否则以普通顶层模块导入时无 ``__package__``，相对导入会抛
        ``attempted relative import with no known parent package``。
        子模块以 ``<module_name>.xxx`` 注册，``_purge_module`` 会在卸载时一并清理。
        单文件插件不受影响。
        """
        entry_file = source_dir / PLUGIN_ENTRY
        spec = importlib.util.spec_from_file_location(module_name, entry_file, submodule_search_locations=[str(source_dir)])
        if spec is None or spec.loader is None:
            raise ImportError(f"无法为 {entry_file} 创建模块规格")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            raise
        return module

    @staticmethod
    def _find_plugin_class(module: ModuleType) -> type[QQPlugin] | None:
        """在模块中查找 QQPlugin 子类（取第一个定义）"""
        for obj in vars(module).values():
            if isinstance(obj, type) and issubclass(obj, QQPlugin) and obj is not QQPlugin:
                return obj
        return None

    @staticmethod
    def _purge_module(module_name: str) -> None:
        """清理模块命名空间（含其子模块），确保热重载不留旧代码引用"""
        for mod_name in [m for m in list(sys.modules) if m == module_name or m.startswith(f"{module_name}.")]:
            sys.modules.pop(mod_name, None)
