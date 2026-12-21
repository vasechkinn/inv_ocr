from ..models import DocumentType, ExtractionResult, OcrBox
from .classifier import classify_document
from .invoice import InvoiceDataExtractor
from .layout import reconstruct_layout
from .tax_invoice import TaxInvoiceDataExtractor
from .upd import UPDDataExtractor

_EXTRACTORS = {
    DocumentType.INVOICE: InvoiceDataExtractor(),
    DocumentType.UPD: UPDDataExtractor(),
    DocumentType.TAX_INVOICE: TaxInvoiceDataExtractor(),
}


def extract_document(
    text_or_boxes: str | list[OcrBox], document_type: DocumentType | None = None
) -> ExtractionResult:
    if isinstance(text_or_boxes, str):
        text = text_or_boxes
        lines = [(line, 1.0) for line in text.splitlines()]
    else:
        text, lines = reconstruct_layout(text_or_boxes)
    kind = document_type or classify_document(text)
    result = _EXTRACTORS[kind].extract_all(text, lines)
    result.auto_detected = document_type is None
    return result
