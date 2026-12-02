import base64
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock

from PIL import Image

from app.modules.qqbot.petpet import service


def test_qq_avatar_api_auth_validation_and_download(test_client, auth_headers, monkeypatch):
    fetch = AsyncMock(return_value=Image.new("RGBA", (32, 32), "blue"))
    monkeypatch.setattr(service, "renderer", lambda: SimpleNamespace(_fetch_avatar=fetch))
    assert test_client.get("/qqbot/petpet/avatar", params={"qq": "123456"}).status_code == 401
    for qq in ("abc", "123", "0", "1234567890123"):
        assert test_client.get("/qqbot/petpet/avatar", headers=auth_headers, params={"qq": qq}).status_code == 422
    fetch.assert_not_awaited()
    response = test_client.get("/qqbot/petpet/avatar", headers=auth_headers, params={"qq": "123456"})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["filename"] == "qq-123456.png"
    image = Image.open(io.BytesIO(base64.b64decode(data["data_url"].split(",", 1)[1])))
    assert image.format == "PNG" and image.size == (32, 32)
    fetch.assert_awaited_once_with(123456)
    fetch.side_effect = RuntimeError("CDN unavailable")
    response = test_client.get("/qqbot/petpet/avatar", headers=auth_headers, params={"qq": "123456"})
    assert response.status_code == 400
    assert "获取 QQ 头像失败" in response.json()["msg"]
