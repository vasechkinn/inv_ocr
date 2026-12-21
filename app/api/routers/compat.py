from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, Db, Jobs, Pipeline
from app.api.schemas.compat import LegacyInvoice, upload_response
from app.api.schemas.documents import DocumentCreate
from app.domain.documents import DocumentFilters
from app.domain.models import DocumentType
from app.infrastructure.db.repositories import list_documents_for_user

from . import auth, documents, ocr

router = APIRouter(include_in_schema=False)
router.add_api_route(
    "/api/auth/register", auth.register, methods=["POST"], dependencies=auth.limited
)
router.add_api_route(
    "/api/auth/token", auth.login, methods=["POST"], dependencies=auth.limited
)


@router.post("/upload/")
async def upload(
    data: ocr.UploadData, pipeline: Pipeline, jobs: Jobs
) -> dict[str, object]:
    return upload_response(await ocr.parse(data, pipeline, jobs))


@router.post("/save/invoice")
def save_invoice(data: DocumentCreate, user: CurrentUser, db: Db) -> dict[str, object]:
    doc, duplicate = documents.save_document(db, user.id, data)
    result = LegacyInvoice.model_validate(doc)
    db.commit()
    return {
        "success": True,
        "message": "Документ сохранён",
        "invoice": result,
        "copy_text": result.model_dump_json(ensure_ascii=False, indent=2),
        "duplicate_warning": duplicate,
    }


@router.get("/save/my-invoices")
def history(
    db: Db,
    user: CurrentUser,
    page: Annotated[int, Query(ge=1, le=100000000)] = 1,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    document_type: DocumentType | None = None,
) -> dict[str, object]:
    docs, total = list_documents_for_user(
        db, user.id, DocumentFilters(document_type), page, limit
    )
    return {
        "success": True,
        "invoices": [LegacyInvoice.model_validate(doc) for doc in docs],
        "total": total,
        "page": page,
        "limit": limit,
        "has_more": page * limit < total,
    }
