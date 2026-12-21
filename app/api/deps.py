from collections.abc import Iterator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.rate_limit import rate_limit
from app.core.security import TokenType, decode_token, oauth2_scheme
from app.infrastructure.db.database import SessionLocal
from app.infrastructure.db.models import User
from app.infrastructure.ocr.pipeline import OcrJobManager, OcrPipeline

auth_limit = rate_limit("auth", "RATE_LIMIT_AUTH_PER_MIN")
ocr_limit = rate_limit("ocr", "RATE_LIMIT_OCR_PER_MIN")


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


Db = Annotated[Session, Depends(get_db)]


def unauthorized() -> HTTPException:
    return HTTPException(
        401, "Неверный токен или учетные данные", headers={"WWW-Authenticate": "Bearer"}
    )


def token_user(db: Session, token: str, kind: TokenType) -> User:
    try:
        payload = decode_token(token, kind)
    except jwt.InvalidTokenError:
        raise unauthorized() from None
    user = db.get(User, int(payload["sub"]))
    if user is None or user.email != payload["email"]:
        raise unauthorized()
    # Не держим открытую транзакцию чтения на время OCR и хеширования.
    db.expunge(user)
    db.rollback()
    return user


def get_current_user(token: Annotated[str, Depends(oauth2_scheme)], db: Db) -> User:
    return token_user(db, token, "access")


def get_ocr_pipeline(request: Request) -> OcrPipeline:
    return request.app.state.ocr_pipeline


def get_job_manager(request: Request) -> OcrJobManager:
    return request.app.state.ocr_jobs


CurrentUser = Annotated[User, Depends(get_current_user)]
Pipeline = Annotated[OcrPipeline, Depends(get_ocr_pipeline)]
Jobs = Annotated[OcrJobManager, Depends(get_job_manager)]
