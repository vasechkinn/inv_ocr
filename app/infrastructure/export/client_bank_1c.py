from app.infrastructure.db.models import Document


def _value(value: object) -> str:
    return (
        "" if value is None else " ".join(str(value).splitlines()).replace("\x00", "")
    )


def export_1c(document: Document) -> str:
    seller, buyer = document.supplier, document.buyer
    number = document.document_number or str(document.id)
    date = document.date.strftime("%d.%m.%Y") if document.date else ""
    amount = f"{document.summ:.2f}" if document.summ is not None else ""
    purpose = f"Оплата по документу № {number}"
    if date:
        purpose += f" от {date}"
    if document.nds_percent == 0:
        purpose += ". Без НДС"
    elif document.nds_sum is not None:
        purpose += f". В том числе НДС {document.nds_sum:.2f}"
    fields = {
        "Номер": number,
        "Дата": date,
        "Сумма": amount,
        "Плательщик": (buyer.buyer_company or buyer.fio) if buyer else None,
        "ПлательщикИНН": buyer.inn_b if buyer else None,
        "ПлательщикКПП": buyer.kpp if buyer else None,
        "Получатель": seller.name_sup if seller else None,
        "ПолучательИНН": seller.inn_sup if seller else None,
        "ПолучательКПП": seller.kpp if seller else None,
        "ПолучательСчет": seller.num_acc if seller else None,
        "ПолучательРасчСчет": seller.num_acc if seller else None,
        "ПолучательБанк1": seller.bank_name if seller else None,
        "ПолучательБИК": seller.bik if seller else None,
        "ПолучательКорсчет": seller.corr_account if seller else None,
        "НазначениеПлатежа": purpose,
    }
    return "\r\n".join(
        [
            "1CClientBankExchange",
            "ВерсияФормата=1.03",
            "Кодировка=Windows",
            "СекцияДокумент=Платежное поручение",
            *(f"{key}={_value(value)}" for key, value in fields.items()),
            "КонецДокумента",
            "КонецФайла",
            "",
        ]
    )
