import re
from dataclasses import asdict
from datetime import date as dt
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    PlainSerializer,
    ValidationInfo,
    field_validator,
)

from app.domain.documents import DocumentData, DocumentFilters
from app.domain.models import DocumentType, ExtractionResult
from app.domain.validators import VALID_VAT_RATES
from app.infrastructure.db.mappers import to_document_data
from app.infrastructure.db.models import Document

Money = Annotated[
    Decimal,
    PlainSerializer(lambda v: format(v, ".2f"), return_type=str, when_used="json"),
]
Amount = Annotated[
    Money, Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)
]
Name = Annotated[str, Field(max_length=256)]
Inn = Annotated[str, Field(pattern=r"^[0-9]{10}(?:[0-9]{2})?$")]
Kpp = Annotated[str, Field(pattern=r"^[0-9]{9}$")]


class DocumentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_type: DocumentType = DocumentType.INVOICE
    document_number: str | None = Field(default=None, max_length=64)
    date: dt | None = None
    summa: Amount | None = Field(
        default=None, validation_alias=AliasChoices("summa", "summ")
    )
    nds_percent: int | None = None
    nds_sum: Amount | None = None
    currency: str = Field(default="RUB", pattern=r"^[A-Z]{3,8}$")
    provider_name: Name | None = None
    provider_inn: Inn | None = None
    provider_kpp: Kpp | None = None
    provider_account: str | None = Field(default=None, pattern=r"^[0-9]{20}$")
    provider_bik: str | None = Field(default=None, pattern=r"^04[0-9]{7}$")
    provider_corr_account: str | None = Field(default=None, pattern=r"^30101[0-9]{15}$")
    provider_bank: Name | None = None
    buyer_name: Name | None = None
    buyer_inn: Inn | None = None
    buyer_kpp: Kpp | None = None
    buyer_fio: Name | None = None
    file_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    original_filename: str | None = Field(default=None, max_length=255)
    raw_text: str = Field(default="", max_length=2_000_000)

    @field_validator("summa", "nds_sum", mode="before")
    @classmethod
    def parse_amount(cls, value: object) -> object:
        if isinstance(value, str) and value.strip():
            clean = value.strip()
            if not re.fullmatch(
                r"(?:[0-9]+|[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+)(?:[.,][0-9]{1,2})?",
                clean,
            ):
                raise ValueError("Введите неотрицательную сумму с точностью до копеек")
            return re.sub(r"\s+", "", clean).replace(",", ".")
        return value

    @field_validator("nds_percent")
    @classmethod
    def vat_rate(cls, value: int | None) -> int | None:
        if value is not None and value not in VALID_VAT_RATES:
            raise ValueError("Неизвестная ставка НДС")
        return value

    @field_validator("*", mode="before")
    @classmethod
    def empty_to_none(cls, value: object, info: "ValidationInfo") -> object:
        if (
            info.field_name != "raw_text"
            and isinstance(value, str)
            and not value.strip()
        ):
            return None
        return value

    def to_domain(self) -> DocumentData:
        fields = self.model_dump(
            include=set(DocumentCreate.model_fields)
            - {"file_hash", "original_filename"}
        )
        return DocumentData(
            ExtractionResult(**fields), self.file_hash, self.original_filename
        )


class DocumentPatch(DocumentCreate):
    def merge(self, doc: Document) -> DocumentData:
        current = DocumentResponse.from_document(doc)
        fields = current.model_dump(include=set(DocumentCreate.model_fields))
        fields.update(self.model_dump(exclude_unset=True))
        return DocumentCreate.model_validate(fields).to_domain()


class DocumentResponse(DocumentCreate):
    id: int
    user_id: int
    buyer_id: int | None
    supplier_id: int | None
    created_at: datetime
    updated_at: datetime
    duplicate_warning: bool = False

    @classmethod
    def from_document(cls, doc: Document, duplicate: bool = False) -> Self:
        data = to_document_data(doc)
        attrs = asdict(data.fields)
        return cls.model_validate(
            {
                **{k: v for k, v in attrs.items() if k in DocumentCreate.model_fields},
                "id": doc.id,
                "user_id": doc.user_id,
                "buyer_id": doc.buyer_id,
                "supplier_id": doc.supplier_id,
                "created_at": doc.created_at,
                "updated_at": doc.updated_at,
                "duplicate_warning": duplicate,
                "file_hash": data.file_hash,
                "original_filename": data.original_filename,
            }
        )


class DocumentPage(BaseModel):
    items: list[DocumentResponse]
    total: int
    page: int
    limit: int
    has_more: bool


class FilterParams(BaseModel):
    document_type: DocumentType | None = None
    date_from: dt | None = None
    date_to: dt | None = None
    inn: Inn | None = None
    q: str | None = Field(default=None, max_length=256)

    def to_domain(self) -> DocumentFilters:
        return DocumentFilters(
            **self.model_dump(include=set(FilterParams.model_fields))
        )


class ListParams(FilterParams):
    page: int = Field(default=1, ge=1, le=100000000)
    limit: int = Field(default=20, ge=1, le=100)
