"""QQ 机器人各功能共用的 LangChain 模型适配。"""

import re
from typing import Any
from urllib.parse import parse_qs, urlsplit, urlunsplit

from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI


GEMINI_PROXY_HOST = "legendary-twilight-b5a896.netlify.app"


def normalize_model_config(config: dict[str, Any]) -> dict[str, Any]:
    """允许粘贴完整请求 URL；将查询串密钥移到独立字段，避免明文回显。"""
    values = dict(config)
    if "base_url" not in values:
        return values
    raw = str(values.get("base_url") or "").strip()
    if not raw:
        values["base_url"] = ""
        return values
    url = urlsplit(raw)
    if url.scheme not in {"https", "http"} or not url.netloc or url.username or url.password:
        raise ValueError("接口地址必须是有效的 HTTP(S) 地址")
    query = parse_qs(url.query)
    if query.get("key") and not values.get("api_key"):
        values["api_key"] = query["key"][0].strip()
    path = url.path.rstrip("/")
    gemini = re.fullmatch(r"(.*)/(v1beta|v1)/models/([^/]+):(?:generateContent|streamGenerateContent)", path)
    if gemini:
        values["provider"] = "google_genai"
        values["model"] = gemini[3]
        path = f"{gemini[1]}/{gemini[2]}"
    elif path.endswith("/chat/completions"):
        path = path.removesuffix("/chat/completions")
    elif path.endswith("/v1/messages"):
        path = path.removesuffix("/v1/messages")
        values["provider"] = "anthropic"
    scheme, netloc = url.scheme, url.netloc
    if url.hostname == "brilliant-dragon-82f6ee.netlify.app":
        scheme, netloc = "https", GEMINI_PROXY_HOST
    values["base_url"] = urlunsplit((scheme, netloc, path, "", ""))
    return values


def build_chat_model(config: dict[str, Any], *, timeout: float, max_retries: int = 1) -> BaseChatModel:
    if config.get("api_candidates"):
        from app.utils.model_failover import FailoverChatModel

        return FailoverChatModel(candidates=config["api_candidates"], request_timeout=timeout)
    config = normalize_model_config(config)
    provider = config.get("provider") or "openai"
    options: dict[str, Any] = {
        "model": config["model"],
        "api_key": config["api_key"],
        "timeout": timeout,
        "max_retries": max_retries,
    }
    options["temperature"] = float(config.get("temperature", 0.7)) if config.get("use_temperature", True) else None
    base_url = config.get("base_url")
    if provider == "google_genai":
        from langchain_google_genai import ChatGoogleGenerativeAI

        if base_url:
            # Google SDK 自行追加 API 版本；代理地址可含路径前缀。
            match = re.fullmatch(r"(.*)/(v1beta|v1)", base_url)
            options["base_url"] = match[1] if match else base_url
            if match:
                options["api_version"] = match[2]
            if urlsplit(base_url).hostname == GEMINI_PROXY_HOST:
                from app.utils.gemini_proxy_transport import GeminiProxyTransport

                options["client_args"] = {"transport": GeminiProxyTransport()}
        return ChatGoogleGenerativeAI(**options, vertexai=False)
    if base_url:
        options["base_url"] = base_url
    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(**options, max_tokens=4096)
    if provider != "openai":
        raise ValueError(f"不支持的 API 协议: {provider}")
    if base_url and urlsplit(base_url).hostname == "api.deepseek.com" and config["model"] in {"deepseek-flash", "deepseek-v4-pro", "deepseek-chat"}:
        # 跨模型工具历史没有 DeepSeek 的 reasoning_content；使用非思考模式接续调用。
        options["extra_body"] = {"thinking": {"type": "disabled"}}
    return ChatOpenAI(**options)
