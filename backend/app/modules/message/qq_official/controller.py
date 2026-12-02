"""QQ 开放平台 HTTP 回调入口。"""

import json

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from ..websocket.service import MessageWebSocketService

OfficialQQRouter = APIRouter(prefix="/official", tags=["QQ 开放平台"])
_MAX_CALLBACK_BYTES = 256 * 1024


@OfficialQQRouter.post("/webhook", summary="接收 QQ 开放平台事件", include_in_schema=False)
async def official_qq_webhook(request: Request) -> Response:
    service = MessageWebSocketService.instance()
    adapter = service.official_adapter
    if adapter is None:
        return Response(status_code=404)
    if request.headers.get("X-Bot-Appid") != adapter.app_id:
        return Response(status_code=403)

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_CALLBACK_BYTES:
            return Response(status_code=413)
        body.extend(chunk)
    raw = bytes(body)
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return Response(status_code=400)
    if not isinstance(payload, dict):
        return Response(status_code=400)
    if payload.get("op") == 13:
        try:
            return JSONResponse(adapter.sign_challenge(payload.get("d")))
        except ValueError:
            return Response(status_code=400)

    if not adapter.verify_event(
        raw, request.headers.get("X-Signature-Timestamp", ""), request.headers.get("X-Signature-Ed25519", ""),
    ):
        return Response(status_code=403)
    if payload.get("op") != 0:
        return Response(status_code=400)
    try:
        event = adapter.parse_event(payload.get("t"), payload.get("d"))
    except ValueError:
        return Response(status_code=400)
    if event is not None and not await service.enqueue_official_event(adapter, event, request.app.state.redis):
        return Response(status_code=503)
    return JSONResponse({"op": 12})
