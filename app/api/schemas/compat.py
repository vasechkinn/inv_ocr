from datetime import date as dt

from pydantic import BaseModel, ConfigDict

from app.domain.models import DocumentType

from .documents import Money
from .ocr import OcrResponse


class _Supplier(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    inn_sup: str | None
    num_acc: str | None
    name_sup: str | None


class _Buyer(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    fio: str | None
    inn_b: str | None
    buyer_company: str | None


class LegacyInvoice(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    document_type: DocumentType
    date: dt | None
    summ: Money | None
    nds_percent: int | None
    nds_sum: Money | None
    buyer_id: int | None
    supplier_id: int | None
    supplier: _Supplier | None
    buyer: _Buyer | None


def upload_response(result: OcrResponse) -> dict[str, object]:
    text = result.raw_text
    fields = result.model_dump(
        mode="json",
        include={
            "date",
            "nds_percent",
            "nds_sum",
            "provider_name",
            "provider_inn",
            "provider_account",
            "buyer_name",
            "buyer_inn",
        },
    )
    total = (
        format(result.summa, ".2f").replace(".", ",")
        if result.summa is not None
        else None
    )
    return {
        "document_type": result.document_type,
        "success": True,
        "message": "Файл успешно обработан",
        "payment_details": {
            **fields,
            "invoice_id": None,
            "total_sum": total,
            "raw_text_preview": text[:500],
        },
        "full_text": {
            **fields,
            "full_text": text,
            "summa": total,
            "accounts_20": result.accounts_20,
            "date": result.date.strftime("%d.%m.%Y") if result.date else None,
            "buyer_fio": result.buyer_fio,
        },
    }
