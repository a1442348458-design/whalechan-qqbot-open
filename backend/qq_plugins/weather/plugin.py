"""天气查询插件（示例插件）。

演示了插件开发的三类能力：
1. ``@command`` 声明命令：``#天气 北京`` / ``#天气 上海``；
2. ``@ai_tool`` 暴露给 AI：用户 @机器人 说"北京今天天气怎么样"时，模型会按描述自动调用；
3. ``on_load`` / ``on_unload`` 生命周期：复用长连接（httpx.AsyncClient）并及时释放。

数据来源：wttr.in（免费、无需注册密钥）。
"""

import httpx

from app.core.logger import logger
from app.modules.qqbot.core.base import CommandContext, QQPlugin, ai_tool, command

WTTR_URL = "https://wttr.in/{city}"
REQUEST_TIMEOUT = 15.0
DEFAULT_CITY = "北京"

# 常见天气描述的中文映射（wttr.in 的 lang=zh 不稳定，做本地兜底翻译）
_WEATHER_ZH: dict[str, str] = {
    "Sunny": "晴",
    "Clear": "晴",
    "Partly cloudy": "局部多云",
    "Cloudy": "多云",
    "Overcast": "阴",
    "Mist": "薄雾",
    "Fog": "雾",
    "Freezing fog": "冻雾",
    "Smoky haze": "烟霾",
    "Haze": "霾",
    "Light drizzle": "毛毛雨",
    "Patchy light drizzle": "零星毛毛雨",
    "Light rain": "小雨",
    "Patchy light rain": "零星小雨",
    "Patchy rain nearby": "附近有零星降雨",
    "Patchy rain possible": "局部有雨",
    "Moderate rain": "中雨",
    "Moderate rain at times": "间歇中雨",
    "Heavy rain": "大雨",
    "Heavy rain at times": "间歇大雨",
    "Light rain shower": "阵雨",
    "Moderate or heavy rain shower": "强阵雨",
    "Thundery outbreaks possible": "可能有雷阵雨",
    "Light freezing rain": "冻雨",
    "Light snow": "小雪",
    "Light snow showers": "阵雪",
    "Moderate snow": "中雪",
    "Moderate or heavy snow showers": "强阵雪",
    "Heavy snow": "大雪",
    "Blizzard": "暴风雪",
    "Light sleet": "小雨夹雪",
    "Sleet": "雨夹雪",
    "Patchy snow possible": "局部有雪",
}


class WeatherPlugin(QQPlugin):
    """天气查询插件"""

    async def on_load(self) -> None:
        """插件加载：创建复用的 HTTP 客户端"""
        self._client = httpx.AsyncClient(
            timeout=REQUEST_TIMEOUT,
            headers={"User-Agent": "curl/8.0"},  # wttr.in 对默认 UA 返回纯文本，指定 UA 以获得 JSON
        )
        logger.debug("天气插件已加载: {}", self.meta.name)

    async def on_unload(self) -> None:
        """插件卸载：释放 HTTP 客户端"""
        await self._client.aclose()

    # ── 命令模式：#天气 北京 ──

    @command("天气", help="查询城市实时天气", usage="#天气 北京")
    async def cmd_weather(self, ctx: CommandContext) -> str:
        city = ctx.args_text.strip() or DEFAULT_CITY
        return await self._query(city)

    # ── AI 工具模式：由模型按用户意图调用 ──

    @ai_tool(description="查询指定城市的当前实时天气（温度、天气现象、湿度、风力）。参数 city：城市名（中文或拼音），例如：北京、上海、深圳、London")
    async def query_weather(self, city: str) -> str:
        return await self._query(city)

    # ── 内部实现 ──

    async def _query(self, city: str) -> str:
        """查询城市天气并格式化为单行文本"""
        try:
            response = await self._client.get(WTTR_URL.format(city=city), params={"format": "j1", "lang": "zh"})
            response.raise_for_status()
            data = response.json()
        except Exception as e:
            logger.warning("天气查询失败: {} | {}", city, e)
            return f"暂时查询不到「{city}」的天气，请稍后再试"

        current = (data.get("current_condition") or [{}])[0]
        area = (data.get("nearest_area") or [{}])[0]
        area_name = self._first_value(area, "areaName") or city
        country = self._first_value(area, "country")
        location = f"{area_name}（{country}）" if country else area_name

        desc = self._translate_desc(current)
        temp = current.get("temp_C", "?")
        feels = current.get("FeelsLikeC", "?")
        humidity = current.get("humidity", "?")
        wind = current.get("windspeedKmph", "?")
        return f"【{location}实时天气】{desc}，气温 {temp}°C（体感 {feels}°C），湿度 {humidity}%，风速 {wind} km/h"

    @staticmethod
    def _first_value(node: dict, key: str) -> str:
        """wttr.in 的字段形如 {"areaName": [{"value": "Beijing"}]}，提取内层 value"""
        values = node.get(key) or []
        if values and isinstance(values, list) and isinstance(values[0], dict):
            return str(values[0].get("value") or "")
        return ""

    @staticmethod
    def _translate_desc(current: dict) -> str:
        """天气描述中文翻译：优先服务端中文，其次本地映射，最后原文"""
        lang_zh = current.get("lang_zh")
        if isinstance(lang_zh, list) and lang_zh and isinstance(lang_zh[0], dict) and lang_zh[0].get("value"):
            return str(lang_zh[0]["value"])
        desc = (current.get("weatherDesc") or [{}])[0].get("value", "未知")
        return _WEATHER_ZH.get(desc, desc)
