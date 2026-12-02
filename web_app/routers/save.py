import logging
import math
import re

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    status,
    Query,
)
from sqlalchemy.orm import Session
from sqlalchemy import desc, select, func
from db import (
    get_db,
    Invoice,
    get_or_create_sup,
    get_or_create_buyer,
    create_invoice,
)
from schemas import (
    DocumentType,
    InvoiceUpdate,
    InvoiceResponse,
    SupplierCreate,
    BuyerCreate,
    InvoiceCreate,
)
from security import get_current_user, User

router = APIRouter(prefix="/save", tags=["Save"])


@router.get("/my-invoices")
async def get_my_invoices(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    page: int = Query(1, ge=1, description="Номер страницы"),
    limit: int = Query(10, ge=1, le=100, description="Количество записей на странице"),
    document_type: DocumentType | None = None,
):
    offset = (page - 1) * limit
    filters = [Invoice.user_id == current_user.id]
    if document_type is not None:
        filters.append(Invoice.document_type == document_type)
    invoices = db.scalars(
        select(Invoice)
        .where(*filters)
        .order_by(desc(Invoice.id))
        .offset(offset)
        .limit(limit)
    ).all()

    total = db.scalar(select(func.count()).select_from(Invoice).where(*filters))

    return {
        "success": True,
        "invoices": [
            InvoiceResponse.model_validate(inv).model_dump() for inv in invoices
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "has_more": offset + len(invoices) < total,
    }


@router.post("/invoice")
def save_inv(
    data: InvoiceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    amount = "".join((data.summa or "").split()).replace(",", ".")
    summ_float = None
    if amount:
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", amount):
            summ_float = float(amount)
        if summ_float is None or not math.isfinite(summ_float):
            raise HTTPException(status_code=422, detail="Введите неотрицательную сумму")

    try:
        supplier_data = SupplierCreate(
            inn_sup=data.provider_inn,
            num_acc=data.provider_account,
            name_sup=data.provider_name or None,
        )
        sup = get_or_create_sup(db, supplier_data)

        buyer_data = BuyerCreate(
            inn_b=data.buyer_inn,
            buyer_company=data.buyer_name or None,
            fio=data.buyer_fio or None,
        )
        buyer = get_or_create_buyer(db, buyer_data)

        invoice_create = InvoiceCreate(
            document_type=data.document_type,
            date=data.date,
            summ=summ_float,
            nds_percent=data.nds_percent,
            nds_sum=data.nds_sum,
            buyer_id=buyer.id,
            supplier_id=sup.id,
        )
        invoice = create_invoice(db, invoice_create, current_user.id)
        response = InvoiceResponse.model_validate(invoice)
        result = {
            "success": True,
            "message": "Документ сохранён",
            "invoice": response.model_dump(),
            "copy_text": response.model_dump_json(ensure_ascii=False, indent=2),
        }
        db.commit()
        return result
    except Exception:
        db.rollback()
        logging.exception("Ошибка сохранения документа")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Внутренняя ошибка сервера",
        )
