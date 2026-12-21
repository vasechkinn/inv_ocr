from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

import bcrypt
import jwt
from fastapi.security import OAuth2PasswordBearer

from .config import get_settings

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")
type TokenType = Literal["access", "refresh"]


def hash_password(password: str) -> str:
    data = password.encode()
    if len(data) > 72:
        raise ValueError("Password exceeds bcrypt's 72 byte limit")
    return bcrypt.hashpw(data, bcrypt.gensalt()).decode()


def verify_password(password: str, hashed_password: str) -> bool:
    data = password.encode()
    try:
        return len(data) <= 72 and bcrypt.checkpw(data, hashed_password.encode())
    except ValueError:
        return False


def _create_token(user_id: int, email: str, kind: TokenType, ttl: timedelta) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "type": kind,
            "sub": str(user_id),
            "email": email,
            "iat": now,
            "exp": now + ttl,
            "jti": uuid4().hex,
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def create_access_token(user_id: int, email: str) -> str:
    return _create_token(
        user_id,
        email,
        "access",
        timedelta(minutes=get_settings().JWT_ACCESS_EXPIRE_MINUTES),
    )


def create_refresh_token(user_id: int, email: str) -> str:
    return _create_token(
        user_id,
        email,
        "refresh",
        timedelta(days=get_settings().JWT_REFRESH_EXPIRE_DAYS),
    )


def decode_token(
    token: str, expected_type: TokenType | None = None
) -> dict[str, str | int]:
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
        options={"require": ["sub", "exp", "type", "email"]},
    )
    subject = payload["sub"]
    if (
        payload["type"] not in ("access", "refresh")
        or expected_type
        and payload["type"] != expected_type
        or not isinstance(subject, str)
        or not subject.isascii()
        or not subject.isdigit()
        or len(subject) > 10
        or not 0 < int(subject) <= 2147483647
        or not isinstance(payload["email"], str)
    ):
        raise jwt.InvalidTokenError("Invalid token claims")
    return payload
