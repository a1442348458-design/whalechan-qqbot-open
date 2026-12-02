"""在模型请求层切换 API，避免重放已经执行的插件工具。"""

import asyncio
import hashlib
import time
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

_health: dict[str, dict[str, Any]] = {}
_last_success: str = ""


def profile_key(config: dict[str, Any]) -> str:
    return hashlib.sha256(repr([config.get(k) for k in ("id", "provider", "model", "base_url", "api_key")]).encode()).hexdigest()


def profile_health(config: dict[str, Any]) -> dict[str, Any]:
    state = _health.get(profile_key(config), {})
    remaining = max(0, int(state.get("retry_at", 0) - time.monotonic()))
    return {"health": "cooldown" if remaining else state.get("health", "untested"), "last_error": state.get("last_error", ""), "retry_after_seconds": remaining}


def last_success_profile() -> str:
    return _last_success


class FailoverChatModel(BaseChatModel):
    candidates: list[dict[str, Any]] = Field(exclude=True, repr=False)
    request_timeout: float = 30
    bound_tools: list[Any] = Field(default_factory=list, exclude=True, repr=False)
    tool_options: dict[str, Any] = Field(default_factory=dict, exclude=True, repr=False)

    @property
    def _llm_type(self) -> str:
        return "qqbot-api-failover"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"bound_tools": list(tools), "tool_options": kwargs})

    def _ordered_candidates(self):
        ready = [c for c in self.candidates if _health.get(profile_key(c), {}).get("retry_at", 0) <= time.monotonic()]
        # 所有接口都在冷却时仅探测最早恢复的一个，避免每条消息等待整条失败链。
        return ready or sorted(self.candidates, key=lambda c: _health.get(profile_key(c), {}).get("retry_at", 0))[:1]

    def _model(self, candidate):
        from app.utils.chat_models import build_chat_model

        model = build_chat_model(candidate, timeout=min(self.request_timeout, candidate.get("request_timeout", 30)), max_retries=0)
        if self.bound_tools and candidate.get("tools_enabled", True):
            return model.bind_tools(self.bound_tools, **self.tool_options)
        return model

    @staticmethod
    def _success(candidate):
        global _last_success
        _last_success = candidate.get("id", "")
        _health[profile_key(candidate)] = {"health": "healthy", "last_error": "", "retry_at": 0}

    @staticmethod
    def _failure(candidate, error):
        # 保存异常类型，不保存可能包含地址、密钥或用户消息的异常正文。
        _health[profile_key(candidate)] = {"health": "failed", "last_error": type(error).__name__, "retry_at": time.monotonic() + 60}

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        errors = []
        last_error = None
        for candidate in self._ordered_candidates():
            try:
                reply = self._model(candidate).invoke(messages, stop=stop, **kwargs)
                if not reply.text.strip() and not reply.tool_calls:
                    raise ValueError("模型返回空回复")
                self._success(candidate)
                return ChatResult(generations=[ChatGeneration(message=reply)])
            except Exception as error:
                last_error = error
                self._failure(candidate, error)
                errors.append(f"{candidate.get('name', candidate.get('model'))}: {type(error).__name__}")
        raise RuntimeError("所有可用 AI API 请求失败：" + "；".join(errors)) from last_error

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        errors = []
        last_error = None
        for candidate in self._ordered_candidates():
            try:
                timeout = min(self.request_timeout, candidate.get("request_timeout", 30))
                reply = await asyncio.wait_for(self._model(candidate).ainvoke(messages, stop=stop, **kwargs), timeout=timeout)
                if not reply.text.strip() and not reply.tool_calls:
                    raise ValueError("模型返回空回复")
                self._success(candidate)
                return ChatResult(generations=[ChatGeneration(message=reply)])
            except Exception as error:
                last_error = error
                self._failure(candidate, error)
                errors.append(f"{candidate.get('name', candidate.get('model'))}: {type(error).__name__}")
        raise RuntimeError("所有可用 AI API 请求失败：" + "；".join(errors)) from last_error
