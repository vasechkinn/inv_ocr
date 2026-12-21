import re
from decimal import Decimal

from ..models import DocumentType
from .amounts import MONEY
from .common import parse_money
from .upd import UPDDataExtractor


class TaxInvoiceDataExtractor(UPDDataExtractor):
    document_type = DocumentType.TAX_INVOICE
    _ROW = re.compile(
        rf"(?<!\w)({MONEY})\s+без\s+акциза?\s+(\d{{1,2}})(?:[,.]00)?\s*%?\s+"
        rf"({MONEY})\s+({MONEY})(?!\d)",
        re.IGNORECASE,
    )

    @staticmethod
    def get_nds_procent(text: str) -> int | None:
        # В части форм знак % опущен между колонками «без акциза» и «НДС».
        rates = set()
        for row in TaxInvoiceDataExtractor._ROW.finditer(text):
            net, tax, gross = (parse_money(row[i]) for i in (1, 3, 4))
            rate = int(row[2])
            if (
                net
                and tax is not None
                and net + tax == gross
                and abs(net * rate / 100 - tax) <= Decimal("0.01")
            ):
                rates.add(rate)
        if not rates:
            return UPDDataExtractor.get_nds_procent(text)
        return next(iter(rates)) if len(rates) == 1 else None


FactDataExtractor = TaxInvoiceDataExtractor
