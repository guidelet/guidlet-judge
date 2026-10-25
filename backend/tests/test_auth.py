"""F1 — auth: login/logout/me/đổi mật khẩu, CSRF, phân quyền."""

from __future__ import annotations

from tests.conftest import csrf_headers, login


async def test_login_ok_sets_cookies(client):
    user = await login(client, "admin", "admin123!")
    assert user["role"] == "ADMIN"
    assert client.cookies.get("ktoxz_session")
    assert client.cookies.get("ktoxz_csrf")
    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["username"] == "admin"


async def test_login_wrong_password(client):
    response = await client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "sai-roi"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_CREDENTIALS"


async def test_me_anonymous(client):
    response = await client.get("/api/v1/auth/me")
    assert response.status_code == 200
    assert response.json()["user"] is None


async def test_change_password_requires_csrf(admin_client):
    response = await admin_client.patch(
        "/api/v1/auth/password",
        json={"currentPassword": "admin123!", "newPassword": "moi8kitu!"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


async def test_change_password_flow(admin_client, client):
    response = await admin_client.patch(
        "/api/v1/auth/password",
        json={"currentPassword": "admin123!", "newPassword": "moi8kitu!"},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 200
    # mật khẩu cũ không dùng lại được
    response = await client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "admin123!"}
    )
    assert response.status_code == 401
    response = await client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "moi8kitu!"}
    )
    assert response.status_code == 200


async def test_logout(admin_client):
    response = await admin_client.post("/api/v1/auth/logout")
    assert response.status_code == 200
    me = await admin_client.get("/api/v1/auth/me")
    assert me.json()["user"] is None


async def test_admin_endpoints_forbid_normal_user(user_client):
    response = await user_client.get("/api/v1/users")
    assert response.status_code == 403
    response = await user_client.post(
        "/api/v1/problems",
        json={"title": "Bài mới", "statement": "Đề"},
        headers=csrf_headers(user_client),
    )
    assert response.status_code == 403


async def test_admin_locks_out_inactive_user(admin_client, client):
    from tests.conftest import create_user

    await create_user(admin_client, "khoa01", "khoa12345")
    users = (await admin_client.get("/api/v1/users")).json()["users"]
    uid = next(u["id"] for u in users if u["username"] == "khoa01")
    response = await admin_client.patch(
        f"/api/v1/users/{uid}",
        json={"active": False},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 200
    assert response.json()["user"]["active"] is False
    response = await client.post(
        "/api/v1/auth/login", json={"username": "khoa01", "password": "khoa12345"}
    )
    assert response.status_code == 401
