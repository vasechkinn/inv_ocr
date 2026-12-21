import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal

VALID_VAT_RATES = {0, 5, 7, 10, 18, 20, 22}


def is_valid_inn_checksum(inn: str) -> bool:
    if not re.fullmatch(r"[0-9]{10}(?:[0-9]{2})?", inn) or not inn.strip("0"):
        return False

    def check(weights: tuple[int, ...]) -> bool:
        value = sum(int(d) * w for d, w in zip(inn, weights))
        return value % 11 % 10 == int(inn[len(weights)])

    if len(inn) == 10:
        return check((2, 4, 10, 3, 5, 9, 4, 6, 8))
    return check((7, 2, 4, 10, 3, 5, 9, 4, 6, 8)) and check(
        (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
    )


def is_valid_kpp(kpp: str) -> bool:
    return bool(re.fullmatch(r"[0-9]{9}", kpp))


def is_valid_bik(bik: str) -> bool:
    return bool(re.fullmatch(r"04[0-9]{7}", bik))


def is_valid_bank_account(account: str, bik: str) -> bool:
    if not is_valid_bik(bik) or not re.fullmatch(r"[0-9]{20}", account):
        return False
    prefix = "0" + bik[4:6] if account.startswith("30101") else bik[-3:]
    return (
        sum(int(d) * (7, 1, 3)[i % 3] for i, d in enumerate(prefix + account)) % 10 == 0
    )


def check_vat_consistency(
    summa: Decimal | None, nds_percent: int | None, nds_sum: Decimal | None
) -> list[str]:
    warnings = []
    if nds_percent is not None and nds_percent not in VALID_VAT_RATES:
        warnings.append("Неизвестная ставка НДС")
    if summa is not None and summa < 0:
        warnings.append("Отрицательная сумма документа")
    if nds_sum is None:
        return warnings
    if nds_sum < 0:
        warnings.append("Отрицательная сумма НДС")
    if summa is not None and nds_sum > summa:
        warnings.append("Сумма НДС превышает сумму документа")
    if summa is not None and nds_percent in VALID_VAT_RATES and nds_percent is not None:
        expected = (summa * nds_percent / (100 + nds_percent)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if abs(expected - nds_sum) > Decimal("0.02"):
            warnings.append("Сумма НДС не соответствует ставке и итогу")
    elif nds_percent == 0 and nds_sum:
        warnings.append("Ненулевая сумма НДС при ставке 0%")
    return warnings


def normalize_company_name(name: str | None) -> str:
    value = unicodedata.normalize("NFKC", name or "").casefold()
    return " ".join(re.sub(r"""["'«»“”„‟‘’`]""", " ", value).split())
