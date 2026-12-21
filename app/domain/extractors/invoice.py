import re
from datetime import date

from ..models import DocumentType, ExtractionResult
from . import amounts, common
from .parties import read_parties


def _payment_block(text: str) -> str:
    parts = re.split(
        r"\b(?:покупатель|заказчик|плательщик|клиент)\b",
        text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )
    if len(parts) == 1:
        return text
    before, after = parts
    # Реквизиты получателя иногда печатают ниже блока покупателя.
    seller = re.search(
        r"\b(?:поставщик|продавец|банк получателя|р/с (?:продавца|поставщика))\b",
        after,
        re.IGNORECASE,
    )
    return before + "\n" + after[seller.start() :] if seller else before


class InvoiceDataExtractor:
    document_type = DocumentType.INVOICE
    get_summa = staticmethod(amounts.gross_amount)
    get_nds_procent = staticmethod(amounts.vat_rate)
    get_nds_sum = staticmethod(amounts.vat_amount)
    get_document_number = staticmethod(common.get_document_number)
    get_num_account = staticmethod(common.accounts)

    def get_provider_bik(self, text: str) -> str | None:
        return common.get_bik(_payment_block(text))

    def get_provider_bank(self, text: str) -> str | None:
        return common.get_bank_name(_payment_block(text))

    def get_provider_corr_account(self, text: str) -> str | None:
        return common.get_corr_account(_payment_block(text))

    def get_data(self, text: str) -> date | None:
        return common.document_header(text)[1]

    def get_provider_inn(self, text: str) -> str | None:
        return read_parties(text)[0].inn

    def get_provider_name(self, text: str) -> str | None:
        return read_parties(text)[0].name

    def get_provider_kpp(self, text: str) -> str | None:
        return read_parties(text)[0].kpp

    def get_buyer_inn(self, text: str) -> str | None:
        return read_parties(text)[1].inn

    def get_buyer_name(self, text: str) -> str | None:
        return read_parties(text)[1].name

    def get_buyer_kpp(self, text: str) -> str | None:
        return read_parties(text)[1].kpp

    def get_fio_buyer(self, text: str) -> str | None:
        return read_parties(text)[1].fio

    def get_provider_num_account(self, text: str) -> str | None:
        block = _payment_block(text)
        labeled = re.search(
            r"\b(?:р/?с|расч[её]тный\s+сч[её]т|сч\.?)\s*(?:поставщика|продавца)?"
            r"\s*[:№]?\s*([0-9OoОоЗзIl -]{20,39})",
            block,
            re.IGNORECASE,
        )
        candidates = common.accounts(labeled[1]) if labeled else []
        return next(
            (
                a
                for a in candidates + common.accounts(block)
                if not a.startswith("30101")
            ),
            None,
        )

    def extract_all(
        self, text: str, lines: list[tuple[str, float]] | None = None
    ) -> ExtractionResult:
        provider, buyer = read_parties(text)
        number, issued = common.document_header(text)
        result = ExtractionResult(
            document_type=self.document_type,
            document_number=number,
            date=issued,
            summa=self.get_summa(text),
            nds_percent=self.get_nds_procent(text),
            nds_sum=self.get_nds_sum(text),
            provider_name=provider.name,
            provider_inn=provider.inn,
            provider_kpp=provider.kpp,
            provider_account=self.get_provider_num_account(text),
            provider_bik=self.get_provider_bik(text),
            provider_corr_account=self.get_provider_corr_account(text),
            provider_bank=self.get_provider_bank(text),
            buyer_name=buyer.name,
            buyer_inn=buyer.inn,
            buyer_kpp=buyer.kpp,
            buyer_fio=buyer.fio,
            accounts_20=self.get_num_account(text),
            raw_text=text,
        )
        return common.build_warnings_and_confidence(
            result,
            lines if lines is not None else [(line, 1.0) for line in text.splitlines()],
        )
