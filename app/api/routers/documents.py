from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import CurrentUser, Db
from app.api.schemas.documents import (
    DocumentCreate,
    DocumentPage,
    DocumentPatch,
    DocumentResponse,
    FilterParams,
    ListParams,
)
from app.infrastructure.db import repositories as repo
from app.infrastructure.db.models import Document
from app.infrastructure.export.client_bank_1c import export_1c
from app.infrastructure.export.csv_export import export_csv

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


def _require(doc: Document | None) -> Document:
    if doc is None:
        raise HTTPException(404, "Документ не найден")
    return doc


def save_document(
    db: Session, user_id: int, data: DocumentCreate
) -> tuple[Document, bool]:
    draft = data.to_domain()
    repo.lock_document_owner(db, user_id)
    duplicate = repo.find_duplicate_document(db, user_id, draft)
    doc = repo.create_document(db, user_id, draft)
    return doc, duplicate is not None


@router.post("", status_code=201)
def create(data: DocumentCreate, db: Db, user: CurrentUser) -> DocumentResponse:
    doc, duplicate = save_document(db, user.id, data)
    response = DocumentResponse.from_document(doc, duplicate)
    db.commit()
    return response


@router.get("")
def list_documents(
    params: Annotated[ListParams, Query()], db: Db, user: CurrentUser
) -> DocumentPage:
    docs, total = repo.list_documents_for_user(
        db, user.id, params.to_domain(), params.page, params.limit
    )
    return DocumentPage(
        items=[DocumentResponse.from_document(doc) for doc in docs],
        total=total,
        page=params.page,
        limit=params.limit,
        has_more=params.page * params.limit < total,
    )


@router.get("/export/csv")
def csv(
    params: Annotated[FilterParams, Query()], db: Db, user: CurrentUser
) -> StreamingResponse:
    docs = repo.iter_documents_for_user(db, user.id, params.to_domain())
    return StreamingResponse(
        export_csv(docs),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="documents.csv"'},
    )


@router.get("/{document_id}")
def get(document_id: int, db: Db, user: CurrentUser) -> DocumentResponse:
    return DocumentResponse.from_document(
        _require(repo.get_document_for_user(db, user.id, document_id))
    )


@router.patch("/{document_id}")
def patch(
    document_id: int, data: DocumentPatch, db: Db, user: CurrentUser
) -> DocumentResponse:
    repo.lock_document_owner(db, user.id)
    doc = _require(repo.get_document_for_user(db, user.id, document_id))
    updated = _require(
        repo.update_document_for_user(db, user.id, document_id, data.merge(doc))
    )
    response = DocumentResponse.from_document(updated)
    db.commit()
    return response


@router.delete("/{document_id}", status_code=204)
def delete(document_id: int, db: Db, user: CurrentUser) -> Response:
    repo.lock_document_owner(db, user.id)
    if not repo.delete_document_for_user(db, user.id, document_id):
        raise HTTPException(404, "Документ не найден")
    db.commit()
    return Response(status_code=204)


@router.get("/{document_id}/export/1c")
def client_bank(document_id: int, db: Db, user: CurrentUser) -> Response:
    doc = _require(repo.get_document_for_user(db, user.id, document_id))
    try:
        content = export_1c(doc).encode("cp1251")
    except UnicodeEncodeError:
        raise HTTPException(
            422, "В документе есть символы вне кодировки Windows-1251"
        ) from None
    return Response(
        content,
        media_type="text/plain; charset=windows-1251",
        headers={
            "Content-Disposition": f'attachment; filename="payment-{document_id}.txt"'
        },
    )
