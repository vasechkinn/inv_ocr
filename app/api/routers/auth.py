from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, Db, auth_limit, token_user, unauthorized
from app.api.schemas.auth import (
    RefreshRequest,
    Token,
    UserCreate,
    UserLogin,
    UserResponse,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from app.infrastructure.db import repositories
from app.infrastructure.db.models import User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
limited = [Depends(auth_limit)]


def _tokens(user: User) -> Token:
    return Token(
        access_token=create_access_token(user.id, user.email),
        refresh_token=create_refresh_token(user.id, user.email),
    )


@router.post("/register", dependencies=limited, status_code=201)
def register(data: UserCreate, db: Db) -> UserResponse:
    try:
        user = repositories.add_user(db, data.email, hash_password(data.password))
        response = UserResponse.model_validate(user)
        db.commit()
        return response
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email уже зарегистрирован") from None


async def login_input(request: Request) -> UserLogin:
    try:
        if request.headers.get("content-type", "").startswith(
            "application/x-www-form-urlencoded"
        ):
            async with request.form() as form:
                return UserLogin.model_validate(
                    {"email": form.get("username"), "password": form.get("password")}
                )
        return UserLogin.model_validate_json(await request.body())
    except ValidationError:
        raise HTTPException(422, "Проверьте email и пароль") from None


login_docs = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {"schema": UserLogin.model_json_schema()},
            "application/x-www-form-urlencoded": {
                "schema": {
                    "type": "object",
                    "required": ["username", "password"],
                    "properties": {
                        "username": {"type": "string"},
                        "password": {"type": "string", "format": "password"},
                    },
                }
            },
        },
    }
}


@router.post("/token", dependencies=limited, openapi_extra=login_docs)
def login(data: Annotated[UserLogin, Depends(login_input)], db: Db) -> Token:
    user = repositories.get_user_by_email(db, data.email)
    if user is None or not verify_password(data.password, user.hashed_password):
        raise unauthorized()
    return _tokens(user)


@router.post("/refresh", dependencies=limited)
def refresh(data: RefreshRequest, db: Db) -> Token:
    return _tokens(token_user(db, data.refresh_token, "refresh"))


@router.get("/me")
def me(user: CurrentUser) -> UserResponse:
    return UserResponse.model_validate(user)
