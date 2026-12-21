import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("TESTING", "1")
os.environ.setdefault("JWT_SECRET_KEY", "a-test-secret-longer-than-thirty-two-bytes")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from app.core.config import get_settings
    from app.core.rate_limit import limiter
    from app.infrastructure.db import database
    from app.main import app

    monkeypatch.setenv("TESTING", "1")
    monkeypatch.setenv("JWT_SECRET_KEY", "a-test-secret-longer-than-thirty-two-bytes")
    monkeypatch.setenv("DB_NAME", str(tmp_path / "test.db"))
    monkeypatch.setenv("DB_TYPE", "sqlite")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("OCR_WARMUP_ON_STARTUP", "0")
    monkeypatch.setenv("ALLOWED_EMAIL_POLICY", "block_foreign")
    monkeypatch.delenv("RATE_LIMIT_ENABLED", raising=False)
    get_settings.cache_clear()
    database.reset_db_engine()
    limiter.clear()
    with TestClient(app) as session:
        yield session
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def users(client: TestClient) -> tuple[dict[str, str], dict[str, str]]:
    from app.core.security import create_access_token
    from app.infrastructure.db.database import SessionLocal
    from app.infrastructure.db.repositories import add_user

    def create(email: str) -> dict[str, str]:
        with SessionLocal.begin() as db:
            user = add_user(db, email, "disabled")
            return {
                "Authorization": f"Bearer {create_access_token(user.id, user.email)}"
            }

    return create("owner@mail.ru"), create("other@mail.ru")
