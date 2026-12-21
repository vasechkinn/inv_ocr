"""Разбор реквизитов сторон с учётом расположения колонок."""

import re
from dataclasses import dataclass

from .common import DIGIT, clean_ocr_digits, get_kpp

_SELLER = r"продавец|поставщик|исполнитель|получатель"
_BUYER = r"покупатель|заказчик|плательщик|клиент"
_SELLER_OF = r"продавца|поставщика|исполнителя|получателя"
_BUYER_OF = r"покупателя|заказчика|плательщика|клиента"
_INN_LABEL = r"инн(?:[ \t]*(?:/|и)[ \t]*[кkж]пп)?"
_ORG = r"[оo0]{3}|ип|пао|оао|зао|ао|нко|гуп|муп"
_ROLE = re.compile(
    rf"(?:(?m:^[ \t]*)|(?<=\t)|(?<=  )|(?<=\|)|(?<!\S)(?=(?:{_SELLER}|{_BUYER})[ \t]*[:(]))"
    rf"\b(?P<name>{_SELLER}|{_BUYER})(?=\b|(?:{_ORG})\b)"
    rf"(?:[ \t]*\((?:{_SELLER}|{_BUYER})\))?[ \t]*[.:]?"
    rf"|\b(?P<key>{_INN_LABEL}|кпп)[ \t]+(?P<of>{_SELLER_OF}|{_BUYER_OF})\b[ \t]*:?",
    re.IGNORECASE,
)
_END = re.compile(
    r"(?:(?m:^[ \t]*)|(?<=\t)|(?<=  ))(?:товары|услуги|на[ин]менование)\b|"
    r"\b(?:основание|"
    r"код товара|итого|всего|руководитель|генеральный директор|директор|главный бухгалтер|"
    r"бухгалтер|подпись|грузополучатель|грузоотправитель|валюта|договор|"
    r"сч[её]т\s+(?:на\s+оплату|фактура))\b|(?:^|\n)\s*№\s+(?:п/п|товар)|"
    r"(?:^|\n)\s*сч[её]т\s*(?:№|N)",
    re.IGNORECASE,
)
_INN = re.compile(
    rf"\b{_INN_LABEL}\s*[:№-]?\s*({DIGIT}{{10}}(?:{DIGIT}{{2}})?)(?!\d)"
    rf"(?:[ \t]*(?:/|[ \t])[ \t]*({DIGIT}{{9}})(?!\d))?",
    re.IGNORECASE,
)
_PERSON = re.compile(
    r"(?:ИП\s+)?([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?\s+"
    r"(?:[А-ЯЁ]\.\s*[А-ЯЁ]\.?|[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+))"
)
_NAME_END = re.compile(
    r"\b(?:(?:инн|кпп|адрес|статус|бик|телефон)(?![а-яёa-z])|тел\.|р/с|к/с|банк получателя|"
    r"расч[её]тный\s+сч[её]т|сч[её]т\s*№)|[,;\n\t|]",
    re.IGNORECASE,
)


@dataclass
class Party:
    name: str | None = None
    inn: str | None = None
    kpp: str | None = None
    fio: str | None = None

    def read(self, fragment: str, *, read_name: bool) -> None:
        block = _END.split(fragment, maxsplit=1)[0].strip(" \r\n\t:;|")
        match = _INN.search(block)
        if match:
            self.inn = self.inn or clean_ocr_digits(match[1])
            if match[2]:
                self.kpp = self.kpp or clean_ocr_digits(match[2])
        self.kpp = self.kpp or get_kpp(block)
        if not read_name or self.name:
            return
        name = _NAME_END.split(block, maxsplit=1)[0].strip(" :;-")
        name = re.sub(
            r"\s*(?:\(\d+[а-яa-z]?\)|\[\d+\])$", "", name, flags=re.IGNORECASE
        )
        if not name or not re.search(r"[а-яёa-z]", name, re.IGNORECASE):
            return
        if person := _PERSON.fullmatch(name):
            self.fio = person[1]
            if not name.startswith("ИП "):
                return
        self.name = name


def _columns(text: str) -> str:
    """Собирает парные строки, в том числе если подписи идут перед обоими значениями."""
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        # Иногда OCR сначала выдаёт обе подписи, а затем значения по столбцам.
        if (
            i < len(lines)
            and (first := _ROLE.fullmatch(line.strip()))
            and (second := _ROLE.fullmatch(lines[i].strip()))
            and bool(first["key"]) == bool(second["key"])
        ):
            line = line.strip() + "\t" + lines[i].strip()
            i += 1
        labels = list(_ROLE.finditer(line))
        if len(labels) != 2 or bool(labels[0]["key"]) != bool(labels[1]["key"]):
            out.append(line)
            continue
        a, b = labels
        left = [line[: b.start()].strip()]
        right = [line[b.start() :].strip()]
        pending = not line[a.end() : b.start()].strip(" \t|")
        if pending and (tail := line[b.end() :].strip(" \t|")):
            parts = re.split(r"\t+| {2,}|\s*\|\s*", tail, maxsplit=1)
            if len(parts) == 2:
                left, right = [a[0], parts[0]], [b[0], parts[1]]
            pending = False
        while (
            i < len(lines) and not _ROLE.search(lines[i]) and not _END.search(lines[i])
        ):
            parts = re.split(r"\t+| {2,}|\s*\|\s*", lines[i].strip(), maxsplit=1)
            if pending and len(parts) == 1:
                parts = re.split(
                    rf"\s+(?=(?:{_ORG})\b|\d{{10,12}}(?:\D|$))",
                    parts[0],
                    maxsplit=1,
                    flags=re.IGNORECASE,
                )
                if (
                    len(parts) == 1
                    and i + 1 < len(lines)
                    and not _ROLE.search(lines[i + 1])
                    and not _END.search(lines[i + 1])
                ):
                    i += 1
                    parts.append(lines[i])
            if len(parts) != 2:
                break
            left.append(parts[0])
            right.append(parts[1])
            pending = False
            i += 1
        if not pending:
            out.extend([*left, *right])
    return "\n".join(out)


def read_parties(text: str) -> tuple[Party, Party]:
    seller, buyer = Party(), Party()
    ordered = _columns(text)
    labels = list(_ROLE.finditer(ordered))
    for index, label in enumerate(labels):
        end = labels[index + 1].start() if index + 1 < len(labels) else len(ordered)
        fragment = ordered[label.end() : end]
        role = label["name"] or label["of"]
        is_buyer = re.fullmatch(rf"{_BUYER}|{_BUYER_OF}", role, re.IGNORECASE)
        target = buyer if is_buyer else seller
        if label["key"]:
            fragment = label["key"] + " " + fragment
        if role.lower() == "исполнитель" and (
            seller.name
            or re.search(
                r"\b(?:итого|всего|руководитель|подпись)\b",
                ordered[: label.start()],
                re.IGNORECASE,
            )
        ):
            continue
        target.read(fragment, read_name=bool(label["name"]))
    # Банковские реквизиты выше первой роли относятся к продавцу.
    first = labels[0].start() if labels else len(ordered)
    seller.read(ordered[:first], read_name=False)
    if not seller.name and labels and (labels[0]["name"] or "").lower() == "получатель":
        prior = ordered[:first].strip().splitlines()
        if prior and re.match(rf"(?:{_ORG})\b", prior[-1], re.IGNORECASE):
            seller.read(prior[-1], read_name=True)
    return seller, buyer
