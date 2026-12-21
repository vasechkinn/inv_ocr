from datetime import date as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.domain.models import DocumentType
from app.infrastructure.ocr.pipeline import ArchiveParseData, OcrJob, ParsedDocument

from .documents import Money


class ExtractionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    document_type: DocumentType
    auto_detected: bool
    document_number: str | None
    date: dt | None
    summa: Money | None
    nds_percent: int | None
    nds_sum: Money | None
    currency: str
    provider_name: str | None
    provider_inn: str | None
    provider_kpp: str | None
    provider_account: str | None
    provider_bik: str | None
    provider_corr_account: str | None
    provider_bank: str | None
    buyer_name: str | None
    buyer_inn: str | None
    buyer_kpp: str | None
    buyer_fio: str | None
    accounts_20: list[str]
    warnings: list[str]
    field_confidence: dict[str, float]
    raw_text: str


class OcrResponse(ExtractionResponse):
    file_hash: str | None
    original_filename: str | None
    cached: bool

    @classmethod
    def from_parse(cls, parsed: ParsedDocument) -> "OcrResponse":
        fields = ExtractionResponse.model_validate(parsed.fields)
        return cls(
            **fields.model_dump(),
            file_hash=parsed.file_hash,
            original_filename=parsed.original_filename,
            cached=parsed.cached,
        )


class SkippedArchiveItem(BaseModel):
    filename: str
    reason: str


class ArchiveItemResponse(BaseModel):
    filename: str
    success: bool
    result: OcrResponse | None = None
    preview_url: str | None = None
    error: str | None = None


class ArchiveParseResponse(BaseModel):
    archive_name: str
    total_files: int
    processed: int
    failed: int
    skipped: list[SkippedArchiveItem]
    items: list[ArchiveItemResponse]

    @classmethod
    def from_parse(cls, name: str, data: ArchiveParseData) -> "ArchiveParseResponse":
        items = [
            ArchiveItemResponse(
                filename=item.filename,
                success=item.result is not None,
                result=OcrResponse.from_parse(item.result) if item.result else None,
                preview_url=item.preview_url,
                error=item.error,
            )
            for item in data.items
        ]
        processed = sum(item.success for item in items)
        return cls(
            archive_name=name,
            total_files=len(items) + len(data.skipped),
            processed=processed,
            failed=len(items) - processed,
            skipped=[
                SkippedArchiveItem(filename=item.filename, reason=item.reason)
                for item in data.skipped
            ],
            items=items,
        )


class JobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed"]
    result: OcrResponse | None = None
    error: str | None = None

    @classmethod
    def from_job(cls, job: OcrJob) -> "JobResponse":
        result = OcrResponse.from_parse(job.result) if job.result else None
        return cls(job_id=job.job_id, status=job.status, result=result, error=job.error)
