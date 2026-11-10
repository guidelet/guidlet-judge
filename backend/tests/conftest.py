"""Cấu hình test: DB Postgres riêng (ktoxzjudge_test trên :5433).

Yêu cầu: docker compose -f infra/docker-compose.yml up -d
"""

from __future__ import annotations

import os

os.environ.setdefault(
    "KTOXZ_DATABASE_URL",
    "postgresql+asyncpg://ktoxzjudge:ktoxzjudge@localhost:5433/ktoxzjudge_test",
)
os.environ.setdefault("KTOXZ_ADMIN_USERNAME", "admin")
# Giá trị chỉ dùng cho test: dịch vụ ngoài luôn được thay bằng fake, không gọi thật (T3).
os.environ.setdefault("KTOXZ_API_HOST", "127.0.0.1")
os.environ.setdefault("KTOXZ_WEB_ORIGIN", "http://test")
os.environ.setdefault("KTOXZ_OLLAMA_BASE_URL", "http://ollama.invalid")
os.environ.setdefault("KTOXZ_CHAT_MODEL", "test-model")
os.environ.setdefault("KTOXZ_TESTGEN_API_URL", "http://testgen.invalid")
os.environ.setdefault("KTOXZ_ADMIN_PASSWORD", "admin123!")

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from ktoxz.adapters.database import Database
from ktoxz.config import get_settings
from ktoxz.container import build_app_container
from ktoxz.models import Base


@pytest.fixture(scope="session")
def event_loop_policy():
    import asyncio

    return asyncio.get_event_loop_policy()


@pytest_asyncio.fixture
async def clean_db():
    """Schema sạch cho mỗi test — dữ liệu test không bao giờ đụng DB dev.

    Mỗi test dùng engine riêng: pool asyncpg neo vào event loop của test,
    pytest-asyncio tạo loop mới cho test kế tiếp.
    """
    database = Database(get_settings().database_url)
    async with database.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with database.engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await database.dispose()


@pytest_asyncio.fixture
async def app(clean_db):
    from ktoxz.main import create_app
    from ktoxz.seed import run_seed

    container = build_app_container(get_settings())
    await run_seed(container.database, container.settings)
    yield create_app(container)
    await container.aclose()


@pytest_asyncio.fixture
async def database(app):
    """DB của app đang test, để kiểm trực tiếp bảng."""
    return app.state.container.database


@pytest_asyncio.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def login(client: AsyncClient, username: str, password: str):
    response = await client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["user"]


def csrf_from(client: AsyncClient) -> str:
    return client.cookies.get("ktoxz_csrf", "")


def csrf_headers(client: AsyncClient) -> dict[str, str]:
    return {"x-csrf-token": csrf_from(client)}


@pytest_asyncio.fixture
async def admin_client(client: AsyncClient) -> AsyncClient:
    await login(client, "admin", "admin123!")
    return client


async def create_user(admin: AsyncClient, username: str, password: str = "password123") -> str:
    response = await admin.post(
        "/api/v1/users",
        json={"username": username, "password": password, "role": "USER"},
        headers=csrf_headers(admin),
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]["id"]


@pytest_asyncio.fixture
async def user_client(admin_client: AsyncClient) -> AsyncClient:
    """Client thứ hai đăng nhập với tài khoản USER thường."""
    from httpx import ASGITransport, AsyncClient

    from ktoxz.main import create_app

    await create_user(admin_client, "sv001", "sinhvien123")
    second = create_app()
    transport = ASGITransport(app=second)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        await login(c, "sv001", "sinhvien123")
        yield c
    await second.state.container.aclose()
