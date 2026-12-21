from dataclasses import dataclass
from datetime import date

from .models import DocumentType, ExtractionResult


@dataclass(slots=True)
class DocumentData:
    fields: ExtractionResult
    file_hash: str | None = None
    original_filename: str | None = None


@dataclass(slots=True)
class DocumentFilters:
    document_type: DocumentType | None = None
    date_from: date | None = None
    date_to: date | None = None
    inn: str | None = None
    q: str | None = None
