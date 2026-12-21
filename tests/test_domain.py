import ast
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.domain.extractors import extract_document
from app.domain.extractors.classifier import classify_document
from app.domain.extractors.common import parse_money, parse_russian_date
from app.domain.extractors.invoice import InvoiceDataExtractor
from app.domain.extractors.layout import boxes_from_plain_text, reconstruct_layout
from app.domain.models import DocumentType, OcrBox
from app.domain.validators import (
    VALID_VAT_RATES,
    check_vat_consistency,
    is_valid_bank_account,
    is_valid_bik,
    is_valid_inn_checksum,
    is_valid_kpp,
    normalize_company_name,
)


def test_domain_layer_isolation() -> None:
    for path in Path("app/domain").rglob("*.py"):
        source = path.read_text()
        for node in ast.walk(ast.parse(source)):
            names = []
            if isinstance(node, ast.Import):
                names = [entry.name for entry in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            for name in names:
                assert name.partition(".")[
                    0
                ] in sys.stdlib_module_names or name.startswith("app.domain")


def test_checksums_and_normalization() -> None:
    for inn in ("7707083893", "500100732259"):
        assert is_valid_inn_checksum(inn)
        assert not is_valid_inn_checksum(inn[:-1] + "0")
    assert not is_valid_inn_checksum("0000000000")
    assert not is_valid_inn_checksum("123456789A")
    assert is_valid_bik("044525225") and not is_valid_bik("014525225")
    assert is_valid_kpp("773601001") and not is_valid_kpp("77360100")
    assert is_valid_bank_account("30101810400000000225", "044525225")
    assert is_valid_bank_account("40702810200000000001", "044525225")
    assert not is_valid_bank_account("40702810200000000002", "044525225")
    assert normalize_company_name('ООО   "Море"') == normalize_company_name(
        " ооо «МОРЕ» "
    )
    assert not check_vat_consistency(Decimal(120), 20, Decimal("20.01"))
    assert check_vat_consistency(Decimal(120), 20, Decimal(99))
    assert check_vat_consistency(Decimal(120), None, Decimal(125))
    assert check_vat_consistency(None, 12, None)


@pytest.mark.parametrize("header", ["Счёт на оплату №", "Счет N", "Счет No", "СЧЕТ №"])
def test_invoice(header: str) -> None:
    text = f"""Дата договора 03.02.2020
Банк получателя: ПАО Сбербанк БИК 044525225
к/с 30101810400000000225
р/с 4070 2810 2000 0000 0001
{header} А-1/4 от 14 янбаря 2026 г.
Поставщик (Исполнитель): ООО «Зоомир», ИНН 77О7О83893, КПП 773601001
Покупатель (Заказчик): ООО "Альфа"
Основание: договор
Итого: 10 000,00
В том числе НДС 20%: 2 000,00
Всего к оплате с НДС: 12 000,00
Главный бухгалтер Иванов И.И."""
    r = extract_document(text)
    assert r.document_type is DocumentType.INVOICE and r.auto_detected
    assert (r.date, r.document_number) == (date(2026, 1, 14), "А-1/4")
    assert r.provider_name == "ООО «Зоомир»"
    assert (r.provider_inn, r.provider_kpp) == ("7707083893", "773601001")
    assert r.provider_bank == "ПАО Сбербанк"
    assert (r.provider_bik, r.provider_corr_account) == (
        "044525225",
        "30101810400000000225",
    )
    assert r.provider_account == "40702810200000000001"
    assert r.buyer_name == 'ООО "Альфа"'
    assert r.buyer_inn is r.buyer_fio is r.buyer_kpp is None
    assert (r.summa, r.nds_percent, r.nds_sum) == (
        Decimal("12000.00"),
        20,
        Decimal("2000.00"),
    )
    assert r.raw_text == text and not r.warnings


@pytest.mark.parametrize(
    "title",
    ["Руководитель", "Генеральный директор", "Главный бухгалтер", "Исполнитель"],
)
def test_buyer_cannot_inherit_supplier(title: str) -> None:
    r = extract_document(
        f"Поставщик: ООО Мир, ИНН 7707083893\nПокупатель:\n{title} Петров П.П."
    )
    assert r.buyer_name is r.buyer_inn is r.buyer_fio is None
    assert extract_document("Плательщик: Петров П.П.").buyer_fio == "Петров П.П."
    assert extract_document("Покупатель: ИП Иванов И.И.").buyer_fio == "Иванов И.И."


@pytest.mark.parametrize(
    "label", ["Всего к оплате", "Итого к оплате", "Всего к оплате с НДС"]
)
def test_totals(label: str) -> None:
    result = extract_document(
        f"Итого 10 000,00\nНДС (22%) — 2 200,00\n{label}: 12\u00a0200,00"
    )
    assert result.summa == Decimal("12200.00")
    assert result.nds_sum == Decimal("2200.00")
    assert parse_money("1.234.567,90") == Decimal("1234567.90")


@pytest.mark.parametrize(
    "label", ["НДС 20%", "НДС 20 проц", "НДС 20 процентов", "НДС 20,00 %", "НДС (7%)"]
)
def test_rate_only(label: str) -> None:
    assert InvoiceDataExtractor().get_nds_sum(label) is None


@pytest.mark.parametrize("label", ["Без налога (НДС)", "НДС не облагается", "Без НДС"])
def test_vat_exempt(label: str) -> None:
    result = extract_document(f"Итого 100.00\n{label}")
    assert (result.nds_percent, result.nds_sum) == (0, Decimal("0.00"))


@pytest.mark.parametrize("rate", sorted(VALID_VAT_RATES))
@pytest.mark.parametrize("label", ["УПД", "Счет-фактура"])
def test_two_column_and_multipage(rate: int, label: str) -> None:
    text = f"""{label} № 37 от «3» октября 2025
Продавец:\tПокупатель:
ООО «Озеро»\tАО Земля
ИНН/КПП продавца:\tИНН/КПП покупателя:
7707083893/773601001\t500100732259/987654321
Наименование товара
Услуга {rate}%
Итого: 15,00\fВсего к оплате (9)
100,00 X {rate},00 {100 + rate},00"""
    result = extract_document(boxes_from_plain_text(text))
    assert result.date == date(2025, 10, 3) and result.document_number == "37"
    assert result.provider_name == "ООО «Озеро»" and result.buyer_name == "АО Земля"
    assert (result.provider_inn, result.provider_kpp) == ("7707083893", "773601001")
    assert (result.buyer_inn, result.buyer_kpp) == ("500100732259", "987654321")
    assert result.summa == Decimal(100 + rate) and result.nds_sum == Decimal(rate)
    assert result.nds_percent == rate


def test_layout_and_classification() -> None:
    boxes = [
        OcrBox("Всего к оплате 500,00", (0, 0, 300, 12), 0.6, 1),
        OcrBox("Покупатель: АО Мир", (300, 13, 390, 24), 0.7),
        OcrBox("Продавец: ООО Заря", [[0, 14], [100, 14], [100, 25], [0, 25]], 0.9),
    ]
    text, lines = reconstruct_layout(boxes)
    assert text == "Продавец: ООО Заря\tПокупатель: АО Мир\nВсего к оплате 500,00"
    assert lines[0][1] == pytest.approx(0.8)
    r = extract_document(boxes, DocumentType.TAX_INVOICE)
    assert not r.auto_detected and r.field_confidence["summa"] == 0.6
    assert classify_document("Счёт-фактура\nСтатус: 2") is DocumentType.UPD
    assert classify_document("Универсальный передаточный документ") is DocumentType.UPD
    assert classify_document("Счет-фактура") is DocumentType.TAX_INVOICE
    assert parse_russian_date("31.02.2024") is None
    assert parse_russian_date("29/02/2024") == date(2024, 2, 29)


def test_stacked_role_labels_and_missing_buyer() -> None:
    result = extract_document("""Счет-фактура №123 от 2026-03-19
Продавец:
Покупатель:
ООО «Луч»
ООО «Мир»
ИНН/КПП продавца:
ИНН/КПП покупателя:
7707083893/773601001
500100732259/987654321""")
    assert result.date == date(2026, 3, 19)
    assert result.provider_name == "ООО «Луч»" and result.buyer_name == "ООО «Мир»"
    assert result.provider_inn == "7707083893" and result.buyer_inn == "500100732259"
    missing = extract_document(
        "Поставщик: ООО Луч\nПокупатель:\nНаименование\nИНН 7707083893"
    )
    assert missing.buyer_inn is missing.buyer_name is None


def test_bank_label_and_payer_account() -> None:
    result = extract_document("""Банк получателя:
ПАО «Ак Барс»
БИК 044525225
Сч. № 30101810400000000225
ИНН 7707083893 КПП 773601001
ООО "Луч"
Получатель
Счет на оплату № 65 от 12.02.2026
Покупатель: ООО Ритм
р/с 40702810200000000001""")
    assert result.provider_bank == "ПАО «Ак Барс»"
    assert result.provider_name == 'ООО "Луч"'
    assert result.provider_account is None


@pytest.mark.parametrize(
    ("seller", "buyer"),
    [
        ("ООО «Поставщик»", "ООО Покупатель"),
        ("ООО Инновации", "ООО Товары и услуги"),
    ],
)
def test_company_name_is_not_a_label(seller: str, buyer: str) -> None:
    result = extract_document(
        f"Поставщик: {seller}, ИНН 7707083893\nПокупатель: {buyer}, ИНН 500100732259"
    )
    assert (result.provider_name, result.buyer_name) == (seller, buyer)
    assert (result.provider_inn, result.buyer_inn) == ("7707083893", "500100732259")
