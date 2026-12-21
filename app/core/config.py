from functools import lru_cache
from secrets import token_urlsafe
from typing import Literal, Self
from urllib.parse import quote

from pydantic import Field, PositiveInt, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    APP_NAME: str = "OCR Invoice Parser"
    ENV: str = "production"
    TESTING: bool = False
    DB_TYPE: Literal["sqlite", "mysql", "postgresql"] = "sqlite"
    DB_NAME: str = "inv_ocr.db"
    DB_USER: str = ""
    DB_PASSWORD: str = Field(default="", repr=False)
    DB_HOST: str = "localhost"
    DB_PORT: int | None = Field(default=None, gt=0, le=65535)
    DB_ECHO: bool = False
    JWT_SECRET_KEY: str = Field(default="", repr=False)
    JWT_ALGORITHM: Literal["HS256"] = "HS256"
    JWT_ACCESS_EXPIRE_MINUTES: PositiveInt = 30
    JWT_REFRESH_EXPIRE_DAYS: PositiveInt = 7
    OCR_DEVICE: Literal["cpu", "gpu"] = "cpu"
    OCR_WARMUP_ON_STARTUP: bool = False
    PADDLEX_HOME: str = "./paddlex_models"
    MAX_UPLOAD_SIZE_MB: PositiveInt = 10
    MAX_ARCHIVE_SIZE_MB: PositiveInt = 50
    MAX_ARCHIVE_UNCOMPRESSED_MB: PositiveInt = 100
    MAX_ARCHIVE_FILES: PositiveInt = 30
    MAX_PDF_PAGES: PositiveInt = 5
    ALLOWED_EMAIL_POLICY: Literal["all", "block_foreign", "allowlist_ru"] = (
        "block_foreign"
    )
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_AUTH_PER_MIN: PositiveInt = 20
    RATE_LIMIT_OCR_PER_MIN: PositiveInt = 60
    LLM_API_BASE_URL: str | None = None
    LLM_API_KEY: str | None = Field(default=None, repr=False)
    LLM_MODEL: str = "gpt-4o-mini"

    @model_validator(mode="after")
    def require_secret(self) -> Self:
        if not self.JWT_SECRET_KEY.strip():
            if not self.TESTING:
                raise ValueError("JWT_SECRET_KEY is required")
            self.JWT_SECRET_KEY = token_urlsafe(48)
        return self

    def get_database_url(self) -> str:
        if self.DB_TYPE == "sqlite":
            return f"sqlite:///{self.DB_NAME}"
        mysql = self.DB_TYPE == "mysql"
        driver = "mysql+pymysql" if mysql else "postgresql+psycopg"
        port = self.DB_PORT or (3306 if mysql else 5432)
        user = quote(self.DB_USER, safe="")
        password = quote(self.DB_PASSWORD, safe="")
        host = self.DB_HOST
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        suffix = "?charset=utf8mb4" if mysql else ""
        return f"{driver}://{user}:{password}@{host}:{port}/{self.DB_NAME}{suffix}"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def get_database_url() -> str:
    return get_settings().get_database_url()
