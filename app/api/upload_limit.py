from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings


class UploadLimit:
    """Ограничивает размер multipart-потока до буферизации файла."""

    _archive = "/api/v1/ocr/parse-archive"
    _paths = frozenset({"/api/v1/ocr/parse", "/api/v1/ocr/jobs", "/upload/", _archive})

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"] not in self._paths
        ):
            await self.app(scope, receive, send)
            return
        # Точный лимит файла проверяется в роуте; здесь есть запас под заголовки multipart.
        settings = get_settings()
        limit_mb = (
            settings.MAX_ARCHIVE_SIZE_MB
            if scope["path"] == self._archive
            else settings.MAX_UPLOAD_SIZE_MB
        )
        remaining = limit_mb * 1024 * 1024 + 65536

        async def bounded_receive() -> Message:
            nonlocal remaining
            message = await receive()
            if message["type"] == "http.request":
                remaining -= len(message.get("body", b""))
                if remaining < 0:
                    raise HTTPException(413, "Файл слишком большой")
            return message

        await self.app(scope, bounded_receive, send)
