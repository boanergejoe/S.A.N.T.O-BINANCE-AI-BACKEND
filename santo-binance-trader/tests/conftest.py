"""Shared test fixtures. Tests never contact Binance and never execute real trades."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
from urllib.parse import urlencode

from cryptography.fernet import Fernet

DB_PATH = Path("test_santo.db").resolve()
DB_PATH.unlink(missing_ok=True)

os.environ.update({
    "ENVIRONMENT": "test",
    "DATABASE_URL": f"sqlite+aiosqlite:///{DB_PATH.as_posix()}",
    "SANTO_SERVICE_TOKEN": "test-service-token-1234567890-change-me",
    "DEV_JWT_SECRET": "test-dev-secret-1234567890",
    "EXCHANGE_CREDENTIALS_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "TRADING_MODE": "PAPER",
    "LIVE_TRADING_ENABLED": "false",
    "FUTURES_ENABLED": "false",
    "AUTOMATIC_TRADING_ENABLED": "false",
    "RUN_BACKGROUND_WORKERS": "false",
    "AI_PROVIDER": "NONE",
    "ALLOWED_ORIGINS": "https://test.base44.app",
})

import jwt  # noqa: E402
import pytest  # noqa: E402
import httpx  # noqa: E402

from app.config import settings  # noqa: E402
from app.database.connection import SessionFactory, init_db  # noqa: E402
from app.database.models import User  # noqa: E402
from app.dependencies import get_db  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _setup_db() -> None:
    asyncio.run(init_db())


@pytest.fixture
async def db():
    from sqlalchemy import delete
    from app.database.models import Base
    async with SessionFactory() as session:
        for table in reversed(Base.metadata.sorted_tables):
            await session.execute(delete(table))
        await session.commit()
        yield session


@pytest.fixture
async def client():
    async def override_db():
        async with SessionFactory() as session:
            yield session
    app.dependency_overrides[get_db] = override_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def user(db):
    existing = (await db.execute(__import__("sqlalchemy").select(User).where(
        User.external_user_id == "test-user-1"))).scalar_one_or_none()
    if existing:
        return existing
    obj = User(external_user_id="test-user-1", email="trader@example.com", role="ADMIN")
    db.add(obj)
    await db.commit()
    return obj


def auth_headers(external_user_id: str = "test-user-1", role: str = "ADMIN") -> dict[str, str]:
    assertion = jwt.encode(
        {"sub": external_user_id, "role": role, "aud": settings.identity_assertion_audience,
         "exp": __import__("time").time() + 300},
        settings.santo_service_token, algorithm="HS256",
    )
    return {
        "X-Santo-Service-Token": settings.santo_service_token,
        "X-Santo-User-Assertion": assertion,
    }
