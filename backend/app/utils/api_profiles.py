"""多套 API 配置的迁移、脱密与请求顺序。"""

from typing import Any

from app.utils.crypto_util import CryptoUtil

PROFILE_FIELDS = ("provider", "model", "base_url", "api_key", "temperature", "tools_enabled", "use_temperature")


def resolve_api_profiles(config: dict[str, Any]) -> dict[str, Any]:
    result = dict(config)
    profiles = config.get("api_profiles")
    if profiles is None:
        profiles = [{"id": "legacy", "name": "原有模型配置", "enabled": True, "request_timeout": 30, **{k: config[k] for k in PROFILE_FIELDS if k in config}}] if config.get("model") and config.get("api_key") else []
    profiles = [{**p, "api_key": CryptoUtil.decrypt_or_keep(p.get("api_key", ""))} for p in profiles]
    result["api_profiles"] = profiles
    enabled = [p for p in profiles if p.get("enabled", True)]
    active_id = config.get("active_profile_id")
    active = next((p for p in enabled if p["id"] == active_id), enabled[0] if enabled else None)
    if active:
        result.update({k: active[k] for k in PROFILE_FIELDS if k in active})
        result["active_profile_id"] = active["id"]
        result["api_candidates"] = [active, *[p for p in enabled if p["id"] != active["id"]]] if config.get("auto_failover", True) else [active]
    else:
        result.update(model="", api_key="", active_profile_id="", api_candidates=[])
    result["auto_failover"] = config.get("auto_failover", True)
    return result
