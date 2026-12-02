"""从当前消息的标准消息段或 QQ 聊天记录卡片提取资源 ID。"""

import json
from typing import Any


def forward_ids(segments) -> list[str]:
    result = []
    for segment in segments or []:
        kind = segment.get("type") if isinstance(segment, dict) else getattr(segment, "type", None)
        data = segment.get("data") if isinstance(segment, dict) else getattr(segment, "data", None)
        if not isinstance(data, dict):
            continue
        identifier = None
        if kind == "forward":
            identifier = data.get("id") or data.get("res_id") or data.get("resid")
        elif kind == "json":
            card = data.get("data")
            if isinstance(card, str) and len(card) <= 65536:
                try:
                    card = json.loads(card)
                except ValueError:
                    continue
            if not isinstance(card, dict) or card.get("app") != "com.tencent.multimsg":
                continue
            meta = card.get("meta")
            detail = meta.get("detail") if isinstance(meta, dict) else None
            if isinstance(detail, dict):
                identifier = detail.get("resid") or detail.get("resId") or detail.get("res_id")
        if isinstance(identifier, (str, int)) and 0 < len(str(identifier).strip()) <= 512:
            value = str(identifier).strip()
            if value not in result:
                result.append(value)
    return result


def forward_content(content: Any) -> str:
    """保留文字并标注媒体，不把图片二进制或卡片原始数据注入模型。"""
    if isinstance(content, str):
        return content[:3000]
    if not isinstance(content, list):
        return "[无法解析的消息内容]"
    parts = []
    for segment in content[:50]:
        if not isinstance(segment, dict):
            continue
        kind = segment.get("type")
        data = segment.get("data") or {}
        if not isinstance(data, dict):
            continue
        if kind == "text":
            parts.append(str(data.get("text", ""))[:3000])
        elif kind == "image":
            parts.append("[图片，尚未解析图片内容]")
        elif kind == "at":
            parts.append(f"@QQ{str(data.get('qq', ''))[:32]}")
        elif kind in {"forward", "json"} and forward_ids([segment]):
            parts.append("[嵌套合并转发，尚未展开]")
        else:
            parts.append(f"[{str(kind)[:20]}消息]")
    return "".join(parts)[:3000]
