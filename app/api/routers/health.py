from fastapi import APIRouter, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import Db

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(request: Request, response: Response, db: Db) -> dict[str, str]:
    ocr = request.app.state.ocr_engine.status
    try:
        db.execute(select(1))
    except SQLAlchemyError:
        response.status_code = 503
        return {"status": "unavailable", "db": "unavailable", "ocr": ocr}
    return {
        "status": "degraded" if ocr == "unavailable" else "ok",
        "db": "ok",
        "ocr": ocr,
    }
