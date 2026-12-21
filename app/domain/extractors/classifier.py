import re

from ..models import DocumentType


def classify_document(text: str) -> DocumentType:
    if re.search(
        r"\b(?:универсальный\s+передаточный\s+документ|упд|статус\s*[:№-]?\s*[12])\b",
        text,
        re.IGNORECASE,
    ):
        return DocumentType.UPD
    if re.search(r"\bсч[её]т[\s\-‐‑–—]+фактура\b", text, re.IGNORECASE):
        return DocumentType.TAX_INVOICE
    return DocumentType.INVOICE
