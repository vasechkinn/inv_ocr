import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_urlsafe

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routers import auth, compat, documents, health, ocr
from app.api.upload_limit import UploadLimit
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.infrastructure.db import database
from app.infrastructure.ocr.engine import OcrEngine
from app.infrastructure.ocr.pipeline import OcrJobManager, OcrPipeline

STATIC = Path(__file__).resolve().parents[1] / "web_app" / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    if settings.TESTING:
        database.Base.metadata.create_all(database.engine)
    engine = OcrEngine(settings)
    jobs = OcrJobManager()
    app.state.ocr_engine = engine
    app.state.ocr_jobs = jobs
    app.state.ocr_executor = jobs.executor
    app.state.ocr_pipeline = OcrPipeline(engine, settings)
    try:
        if settings.OCR_WARMUP_ON_STARTUP:
            await asyncio.get_running_loop().run_in_executor(
                jobs.executor, engine.warmup
            )
        yield
    finally:
        await asyncio.to_thread(jobs.shutdown)
        database.engine.dispose()


app = FastAPI(
    title=get_settings().APP_NAME, lifespan=lifespan, docs_url=None, redoc_url=None
)
app.add_middleware(UploadLimit)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
for router in (auth.router, ocr.router, documents.router, health.router, compat.router):
    app.include_router(router)


@app.exception_handler(RequestValidationError)
async def validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    # Не возвращаем значения полей (пароли, токены, данные документов) в ответах об ошибках.
    detail = [{k: err[k] for k in ("loc", "msg", "type")} for err in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.middleware("http")
async def security_headers(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    nonce = token_urlsafe(24)
    request.state.nonce = nonce
    response = await call_next(request)
    response.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin",
            "Content-Security-Policy": (
                "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
                f"script-src 'self' 'nonce-{nonce}' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "
                "img-src 'self' data: blob:; frame-src 'self' blob:; "
                "font-src 'self' https://cdnjs.cloudflare.com; form-action 'self'"
            ),
        }
    )
    if (
        request.url.path.startswith("/static/scripts/")
        or request.url.path == "/static/style.css"
    ):
        response.headers["Cache-Control"] = "no-cache"
    elif not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/docs", include_in_schema=False)
async def docs(request: Request) -> HTMLResponse:
    page = get_swagger_ui_html(openapi_url="/openapi.json", title=app.title)
    html = (
        bytes(page.body)
        .decode()
        .replace("<script>", f'<script nonce="{request.state.nonce}">')
    )
    return HTMLResponse(html)


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")
