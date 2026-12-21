import re
from decimal import Decimal

from ..models import DocumentType
from ..validators import VALID_VAT_RATES
from . import amounts
from .common import parse_money
from .invoice import InvoiceDataExtractor

_CELL = rf"({amounts.MONEY})(?![\d.,])"
_TOTALS = re.compile(
    rf"\b{amounts.FINAL}\s*(?:\(\d+\))?{amounts.SEP}"
    rf"{_CELL}[\s|]+(?:[xх×][\s|]+)?{_CELL}[\s|]+{_CELL}",
    re.IGNORECASE,
)
_TRANSLATE = str.maketrans("abcehkmoprtxy", "авсенкморгтху")


def _totals(text: str) -> tuple[Decimal, Decimal, Decimal] | None:
    # Числовые фрагменты не трогаем, нормализуем похожие символы только в подписях.
    label_text = re.sub(
        r"[a-zа-яё]+", lambda m: m[0].translate(_TRANSLATE), text.lower()
    )
    for row in reversed(list(_TOTALS.finditer(label_text))):
        net, tax, gross = (parse_money(value) for value in row.groups())
        if (
            net is not None
            and tax is not None
            and gross is not None
            and net + tax == gross
        ):
            return net, tax, gross
    return None


class UPDDataExtractor(InvoiceDataExtractor):
    document_type = DocumentType.UPD

    @staticmethod
    def get_summa(text: str) -> Decimal | None:
        totals = _totals(text)
        return totals[2] if totals else amounts.gross_amount(text)

    @staticmethod
    def get_nds_sum(text: str) -> Decimal | None:
        totals = _totals(text)
        return totals[1] if totals else amounts.vat_amount(text)

    @staticmethod
    def get_nds_procent(text: str) -> int | None:
        rates = {int(rate) for rate in re.findall(amounts.RATE, text, re.IGNORECASE)}
        if not rates and not amounts.NO_VAT.search(text):
            totals = _totals(text)
            if totals and totals[0] > 0:
                net, tax, _ = totals
                rates = {
                    r
                    for r in VALID_VAT_RATES
                    if abs(net * r / 100 - tax) <= Decimal("0.01")
                }
        if len(rates) > 1:
            return None
        return next(iter(rates)) if rates else amounts.vat_rate(text)
