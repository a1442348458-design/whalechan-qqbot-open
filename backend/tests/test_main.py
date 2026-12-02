"""应用入口与 SQLite 登录流程测试。"""

import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from app.config.setting import settings


def test_check_health(test_client: TestClient) -> None:
    response = test_client.get("/monitor/health/check/")
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["code"] == 0


def test_sqlite_login_records_audit(test_client: TestClient) -> None:
    response = test_client.post(
        "/system/auth/login",
        data={"username": "admin", "password": "admin123"},
    )
    assert response.status_code == 200
    assert response.json()["data"]["access_token"]

    with closing(sqlite3.connect(settings.DATABASE_NAME)) as db:
        row = db.execute(
            "SELECT status FROM sys_login_log WHERE username = ? ORDER BY id DESC LIMIT 1",
            ("admin",),
        ).fetchone()
        operation = db.execute(
            "SELECT response_code FROM sys_operation_log WHERE request_path LIKE ? ORDER BY id DESC LIMIT 1",
            ("%/system/auth/login",),
        ).fetchone()
    assert row == (1,)
    assert operation == (200,)
