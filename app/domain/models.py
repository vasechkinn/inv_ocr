from dataclasses import dataclass, field
from datetime import date as dt
from decimal import Decimal
from enum import Enum


class DocumentType(str, Enum):
    INVOICE = "invoice"
    TAX_INVOICE = "tax_invoice"
    UPD = "upd"


@dataclass(slots=True)
class OcrBox:
    text: str
    bbox: list[list[float]] | tuple[float, float, float, float]
    score: float = 1.0
    page: int = 0


@dataclass(slots=True)
class ExtractionResult:
    document_type: DocumentType
    auto_detected: bool = False
    document_number: str | None = None
    date: dt | None = None
    summa: Decimal | None = None
    nds_percent: int | None = None
    nds_sum: Decimal | None = None
    currency: str = "RUB"
    provider_name: str | None = None
    provider_inn: str | None = None
    provider_kpp: str | None = None
    provider_account: str | None = None
    provider_bik: str | None = None
    provider_corr_account: str | None = None
    provider_bank: str | None = None
    buyer_name: str | None = None
    buyer_inn: str | None = None
    buyer_kpp: str | None = None
    buyer_fio: str | None = None
    accounts_20: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    field_confidence: dict[str, float] = field(default_factory=dict)
    raw_text: str = ""
