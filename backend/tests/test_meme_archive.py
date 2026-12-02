from datetime import datetime, timedelta
from io import BytesIO

from PIL import Image

from app.modules.qqbot.meme_archive import service

API = "/qqbot/meme-archive"


def test_archive_preserves_originals_and_allows_duplicate_filenames(test_client, auth_headers, tmp_path, monkeypatch):
    monkeypatch.setattr(service, "ARCHIVE_DIR", tmp_path / "archive")

    def upload(color):
        output = BytesIO()
        frame = Image.new("RGB", (16, 16), color)
        extra = Image.new("RGB", (16, 16), "green")
        frame.save(output, "GIF", save_all=True, append_images=[extra], duration=100, loop=0)
        content = output.getvalue()
        response = test_client.post(f"{API}/upload", headers=auth_headers, files={"file": ("猫.gif", content, "image/gif")})
        assert response.status_code == 200, response.text
        return response.json()["data"]["id"], content

    first_id, first_content = upload("red")
    bad_upload = test_client.post(f"{API}/upload", headers=auth_headers, files={"file": ("坏图.png", b"invalid", "image/png")})
    assert bad_upload.status_code == 400
    second_id, second_content = upload("blue")
    assert first_id != second_id

    page = test_client.get(f"{API}/list", headers=auth_headers, params={"keyword": "猫", "page_size": 1}).json()["data"]
    assert page["total"] == 2
    assert page["has_next"] is True
    item = page["items"][0]
    assert item["id"] == second_id
    assert item["filename"] == "猫.gif"
    assert datetime.fromisoformat(item["created_time"]).utcoffset() == timedelta(0)
    assert item["thumbnail"].startswith("data:image/webp;base64,")
    first_url = f"{API}/{first_id}/original"
    second_url = f"{API}/{second_id}/original"
    assert test_client.get(first_url).status_code == 401
    assert test_client.get(first_url, headers=auth_headers).content == first_content
    original = test_client.get(second_url, headers=auth_headers)
    assert original.headers["content-type"] == "image/gif"
    assert original.content == second_content

    assert test_client.delete(f"{API}/{first_id}", headers=auth_headers).status_code == 200
    assert test_client.get(first_url, headers=auth_headers).status_code == 404
    assert test_client.get(second_url, headers=auth_headers).content == second_content
    assert not any(path.name.startswith(".") for path in service.ARCHIVE_DIR.iterdir())
