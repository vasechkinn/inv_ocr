import csv
from collections.abc import Iterable, Iterator
from io import StringIO

from app.infrastructure.db.models import Document


def sanitize_spreadsheet_cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text.lstrip(" \ufeff").startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + text
    return text


def export_csv(documents: Iterable[Document]) -> Iterator[str]:
    with StringIO(newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            (
                "ID",
                "Тип",
                "Номер",
                "Дата",
                "Сумма",
                "Валюта",
                "НДС (%)",
                "Сумма НДС",
                "Поставщик",
                "ИНН поставщика",
                "КПП поставщика",
                "Расчётный счёт",
                "БИК",
                "Корр. счёт",
                "Банк",
                "Покупатель",
                "ИНН покупателя",
                "КПП покупателя",
                "ФИО",
            )
        )
        yield "\ufeff" + stream.getvalue()
        for doc in documents:
            seller, buyer = doc.supplier, doc.buyer
            cells = (
                doc.id,
                doc.document_type,
                doc.document_number,
                doc.date,
                doc.summ,
                doc.currency,
                doc.nds_percent,
                doc.nds_sum,
                seller.name_sup if seller else None,
                seller.inn_sup if seller else None,
                seller.kpp if seller else None,
                seller.num_acc if seller else None,
                seller.bik if seller else None,
                seller.corr_account if seller else None,
                seller.bank_name if seller else None,
                buyer.buyer_company if buyer else None,
                buyer.inn_b if buyer else None,
                buyer.kpp if buyer else None,
                buyer.fio if buyer else None,
            )
            stream.seek(0)
            stream.truncate()
            writer.writerow(map(sanitize_spreadsheet_cell, cells))
            yield stream.getvalue()
