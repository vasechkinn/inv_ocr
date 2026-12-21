from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.config import get_settings

_FOREIGN = frozenset(
    [
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "yahoo.ru",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "icloud.com",
        "me.com",
        "mac.com",
        "protonmail.com",
        "proton.me",
        "mail.com",
        "aol.com",
        "zoho.com",
        "gmx.com",
        "gmx.de",
        "tutanota.com",
        "tuta.io",
        "yandex.com",
    ]
)
_RUSSIAN = frozenset(
    [
        "mail.ru",
        "bk.ru",
        "list.ru",
        "inbox.ru",
        "internet.ru",
        "yandex.ru",
        "ya.ru",
        "rambler.ru",
    ]
)


class UserLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72, repr=False)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value.encode()) > 72:
            raise ValueError("Пароль длиннее 72 байт")
        return value


class UserCreate(UserLogin):
    password: str = Field(min_length=6, max_length=72, repr=False)

    @field_validator("email")
    @classmethod
    def validate_domain(cls, value: str) -> str:
        domain = value.rsplit("@", 1)[1]
        policy = get_settings().ALLOWED_EMAIL_POLICY
        if (policy == "block_foreign" and domain in _FOREIGN) or (
            policy == "allowlist_ru" and domain not in _RUSSIAN
        ):
            raise ValueError("Регистрация с этим почтовым доменом запрещена")
        return value


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    created_at: datetime


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str = Field(repr=False, max_length=4096)
