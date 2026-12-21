import re
from decimal import Decimal

from .common import DIGIT, clean_ocr_digits, parse_money

MONEY = rf"(?:{DIGIT}{{1,3}}(?:[ \u00a0\u202f.,]{DIGIT}{{3}})+|{DIGIT}{{1,14}})(?:[,.]{DIGIT}{{1,2}})?"
PERCENT = r"(?:%|проц[а-яё]*\.?)"
RATE = rf"(?<![\d.,])([0-9]{{1,3}})(?:[,.]00)?\s*{PERCENT}"
NO_VAT = re.compile(
    r"\b(?:без\s+(?:налога\s*\(?\s*)?ндс\b\)?|ндс\s+не\s+облагается)", re.IGNORECASE
)
FINAL = r"(?:всего|итого)\s+к\s+оплате(?:\s+с\s+ндс)?"
SEP = r"[\s:;=|–—-]*"
_AMOUNT = re.compile(rf"({MONEY})(?![\w.,]|\s*{PERCENT})", re.IGNORECASE)
_FINAL_LABELS = [
    re.compile(rf"\b(?:{p}){SEP}", re.IGNORECASE)
    for p in (
        FINAL,
        r"к\s+оплате|итого\s+с\s+ндс|всего\s+с\s+ндс|на\s+сумму",
        r"итого(?:\s+без\s+ндс)?|всего(?!\s+наименований)",
    )
]
_RATE_LABEL = re.compile(rf"\bндс{SEP}\(?\s*{RATE}", re.IGNORECASE)
_VAT = re.compile(
    rf"\bндс\b{SEP}(?:\(?\s*(?:по\s+ставке\s+)?{RATE}\s*\)?{SEP})?", re.IGNORECASE
)


def _amount_after(text: str, pos: int) -> Decimal | None:
    match = _AMOUNT.match(text, pos)
    if not match or not re.search(r"\d", match[1]):
        return None
    return parse_money(match[1])


def gross_amount(text: str) -> Decimal | None:
    for label in _FINAL_LABELS:
        for m in reversed(list(label.finditer(text))):
            if (value := _amount_after(text, m.end())) is not None:
                return value
    rubles = re.search(
        rf"(?<!\w)({MONEY})\s*(?:руб\b|рублей|р\.|₽)", text, re.IGNORECASE
    )
    return parse_money(rubles[1]) if rubles else None


def vat_rate(text: str) -> int | None:
    if m := _RATE_LABEL.search(text):
        return int(m[1])
    if m := re.search(rf"ставка\s+ндс{SEP}({DIGIT}{{1,2}})(?!\d)", text, re.IGNORECASE):
        return int(clean_ocr_digits(m[1]))
    return 0 if NO_VAT.search(text) else None


def vat_amount(text: str) -> Decimal | None:
    for match in reversed(list(_VAT.finditer(text))):
        before = text[max(match.start() - 25, 0) : match.start()]
        if re.search(
            r"(?:\bс|\bбез|ставка|без\s+налога\s*\()\s*$", before, re.IGNORECASE
        ):
            continue
        if (value := _amount_after(text, match.end())) is not None:
            return value
    if NO_VAT.search(text):
        return Decimal("0.00")
    return None
