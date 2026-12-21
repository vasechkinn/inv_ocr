import re
from dataclasses import fields
from datetime import date
from decimal import Decimal
from difflib import get_close_matches
from statistics import fmean

from .. import validators
from ..models import ExtractionResult

DIGIT = r"[0-9OoОоЗзIiLl]"
_MONTHS = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
_DATE = re.compile(
    rf'(?<!\d)(?:(\d{{4}}-\d{{2}}-\d{{2}})|[«"“]?({DIGIT}{{1,2}})[»"”]?(?:\s+([а-яёa-z0-9]{{3,10}})\s+'
    rf"|[ \t]*[./ -][ \t]*({DIGIT}{{1,2}})[ \t]*[./ -][ \t]*)({DIGIT}{{4}}))(?!\d)",
    re.IGNORECASE,
)
_HEADER = re.compile(
    r"\b(?:сч[её]т(?:[\s\-‐‑–—]+фактура|\s+на\s+оплату)?|упд|"
    r"универсальный\s+передаточный\s+документ)\s*[:.]?\s*(?:№|N[оo.]?)\s*"
    r"(?P<number>[\w][\w./\-–]*)(?=\s|$|[,;])",
    re.IGNORECASE,
)
_ACCOUNT = re.compile(rf"(?<!\w){DIGIT}(?:[ \-]?{DIGIT}){{19}}(?!\w)")
_MONEY = re.compile(r"[0-9]{1,14}(?:[,.][0-9]{1,2})?")


def clean_ocr_digits(fragment: str) -> str:
    """Вызывать только на числовых фрагментах, не на всей строке."""
    return fragment.translate(str.maketrans("OoОоЗзIiLlİı|", "0000331111111"))


def parse_money(raw: str) -> Decimal | None:
    value = clean_ocr_digits(re.sub(r"\s+", "", raw))
    value = re.sub(r"[.,](?=\d{3}(?:[.,]|$))", "", value)
    if not _MONEY.fullmatch(value):
        return None
    return Decimal(value.replace(",", ".")).quantize(Decimal("0.01"))


def parse_russian_date(text: str) -> date | None:
    for m in _DATE.finditer(text):
        iso, day, word, number, year = m.groups()
        if iso:
            try:
                return date.fromisoformat(iso)
            except ValueError:
                continue
        if word:
            word = word.lower().translate(str.maketrans("aeopcx0", "аеорсхо"))
            if word.isdigit():
                continue
            # Одна ошибочная буква в названии месяца после OCR (например, "янбаря").
            matches = get_close_matches(word, _MONTHS, n=1, cutoff=0.73)
            if not matches:
                continue
            month = _MONTHS.index(matches[0]) + 1
        else:
            month = int(clean_ocr_digits(number))
        try:
            return date(int(clean_ocr_digits(year)), month, int(clean_ocr_digits(day)))
        except ValueError:
            continue
    return None


def document_header(text: str) -> tuple[str | None, date | None]:
    first = None
    for m in _HEADER.finditer(text):
        number = m["number"].rstrip(".")
        if len(number) == 20 and number.isdigit():
            continue
        first = first or number
        tail = text[m.end() : m.end() + 80].lstrip()
        tail = re.sub(r"^[оo][тt]\s*[:.]?\s*", "", tail, flags=re.IGNORECASE)
        if (found := _DATE.match(tail)) and (parsed := parse_russian_date(found[0])):
            return number, parsed
    if not first:
        fallback = re.search(
            r"(?:№|\bN[оo.]?)\s*([\w./-]+)\s+от\b", text, re.IGNORECASE
        )
        first = fallback[1] if fallback else None
    return first, parse_russian_date(text)


def get_document_number(text: str) -> str | None:
    return document_header(text)[0]


def accounts(text: str) -> list[str]:
    return list(
        dict.fromkeys(
            re.sub(r"[ -]", "", clean_ocr_digits(m[0]))
            for m in _ACCOUNT.finditer(text)
            if re.search(r"\d", m[0])
        )
    )


def get_kpp(text: str) -> str | None:
    match = re.search(
        rf"\b[кk]пп(?:\s+\w+а)?\s*[:№-]?\s*({DIGIT}{{9}})(?!\d)", text, re.IGNORECASE
    )
    return clean_ocr_digits(match[1]) if match else None


def get_bik(text: str) -> str | None:
    match = re.search(
        rf"\bбик(?:\s+банка)?\s*[:№-]?\s*({DIGIT}{{9}})(?!\d)", text, re.IGNORECASE
    )
    return clean_ocr_digits(match[1]) if match else None


def get_corr_account(text: str) -> str | None:
    return next((a for a in accounts(text) if a.startswith("30101")), None)


def get_bank_name(text: str) -> str | None:
    has_label = False
    for row in text.splitlines():
        label = re.match(
            r"^\s*банк(?:\s+(?:получателя|поставщика|продавца))?\b\s*[:\-]?\s*",
            row,
            re.IGNORECASE,
        )
        value = row[label.end() :] if label else row
        if label and not value.strip():
            has_label = True
            continue
        value = re.split(
            r"\b(?:БИК|к/с|р/с|сч\.|корр\.|ИНН|банк получателя)|\t",
            value,
            flags=re.IGNORECASE,
        )[0].strip(" ,;:")
        if (
            value
            and (label or has_label or re.search(r"банк\b", value, re.IGNORECASE))
            and re.search(r"[а-яёa-z]", value, re.IGNORECASE)
            and not re.match(
                r"^(?:поставщик|покупатель|продавец|получателя$)", value, re.IGNORECASE
            )
        ):
            return value
        has_label = False
    return None


def invalid_fields(result: ExtractionResult) -> dict[str, str]:
    issues = {}
    for key, label, check in (
        ("provider_inn", "ИНН поставщика", validators.is_valid_inn_checksum),
        ("buyer_inn", "ИНН покупателя", validators.is_valid_inn_checksum),
        ("provider_kpp", "КПП поставщика", validators.is_valid_kpp),
        ("buyer_kpp", "КПП покупателя", validators.is_valid_kpp),
        ("provider_bik", "БИК", validators.is_valid_bik),
    ):
        value = getattr(result, key)
        if value and not check(value):
            issues[key] = f"Проверьте {label} ({key})"
    for key in ("provider_account", "provider_corr_account"):
        value = getattr(result, key)
        if not value:
            continue
        if not re.fullmatch(r"[0-9]{20}", value) or (
            key == "provider_corr_account" and not value.startswith("30101")
        ):
            issues[key] = f"Проверьте номер счёта ({key})"
        elif result.provider_bik and not validators.is_valid_bank_account(
            value, result.provider_bik
        ):
            issues[key] = f"Контрольный ключ счёта не соответствует БИК ({key})"
    return issues


def build_warnings_and_confidence(
    result: ExtractionResult, lines: list[tuple[str, float]]
) -> ExtractionResult:
    issues = invalid_fields(result)
    warnings = list(issues.values())
    for key, label in (
        ("date", "дата"),
        ("summa", "сумма"),
        ("provider_inn", "ИНН поставщика"),
    ):
        if getattr(result, key) is None:
            warnings.append(f"Не найдено поле {label} ({key})")
    vat = validators.check_vat_consistency(
        result.summa, result.nds_percent, result.nds_sum
    )
    result.warnings = warnings + vat
    scores = {}
    average = fmean(score for _, score in lines) if lines else 0.0
    source = [
        (re.sub(r"\s", "", line).replace(",", "."), score) for line, score in lines
    ]
    for field in fields(result):
        key = field.name
        value = getattr(result, key)
        if key in {
            "raw_text",
            "document_type",
            "currency",
            "auto_detected",
        } or not isinstance(value, (str, date, int, Decimal)):
            continue
        token = value.strftime("%d.%m.%Y") if isinstance(value, date) else str(value)
        token = re.sub(r"\s", "", token).replace(",", ".")
        score = next(
            (score for line, score in reversed(source) if token and token in line),
            average,
        )
        if key in issues or (vat and key in {"nds_percent", "nds_sum", "summa"}):
            score *= 0.5
        scores[key] = round(max(0.0, min(1.0, score)), 4)
    result.field_confidence = scores
    return result
