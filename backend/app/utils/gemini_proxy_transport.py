"""兼容代理错误标记 gzip 的 JSON 响应，保留正常压缩响应。"""

import httpx


def _repair_response(response: httpx.Response, body: bytes) -> httpx.Response:
    headers = response.headers.copy()
    if body.lstrip().startswith((b"{", b"[")):
        headers.pop("content-encoding", None)
    return httpx.Response(response.status_code, headers=headers, content=body, request=response.request)


class GeminiProxyTransport(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """同步与异步共用；内层客户端保留系统代理设置。"""

    def __init__(self) -> None:
        self._sync = httpx.Client()
        self._async = httpx.AsyncClient()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self._sync.send(request, stream=True)
        if response.headers.get("content-encoding", "").lower() != "gzip":
            return response
        try:
            return _repair_response(response, b"".join(response.iter_raw()))
        finally:
            response.close()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._async.send(request, stream=True)
        if response.headers.get("content-encoding", "").lower() != "gzip":
            return response
        try:
            return _repair_response(response, b"".join([part async for part in response.aiter_raw()]))
        finally:
            await response.aclose()

    def close(self) -> None:
        self._sync.close()

    async def aclose(self) -> None:
        await self._async.aclose()
