from app.domain.documents import DocumentData
from app.domain.models import DocumentType, ExtractionResult

from .models import Document


def to_document_data(doc: Document) -> DocumentData:
    supplier, buyer = doc.supplier, doc.buyer
    fields = ExtractionResult(
        document_type=DocumentType(doc.document_type),
        document_number=doc.document_number,
        date=doc.date,
        summa=doc.summ,
        nds_percent=doc.nds_percent,
        nds_sum=doc.nds_sum,
        currency=doc.currency,
        raw_text=doc.raw_text or "",
        provider_name=supplier.name_sup if supplier else None,
        provider_inn=supplier.inn_sup if supplier else None,
        provider_kpp=supplier.kpp if supplier else None,
        provider_account=supplier.num_acc if supplier else None,
        provider_bik=supplier.bik if supplier else None,
        provider_corr_account=supplier.corr_account if supplier else None,
        provider_bank=supplier.bank_name if supplier else None,
        buyer_name=buyer.buyer_company if buyer else None,
        buyer_inn=buyer.inn_b if buyer else None,
        buyer_kpp=buyer.kpp if buyer else None,
        buyer_fio=buyer.fio if buyer else None,
    )
    return DocumentData(fields, doc.file_hash, doc.original_filename)
