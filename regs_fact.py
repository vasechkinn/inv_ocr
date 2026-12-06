"""Реквизиты счёта-фактуры из построчного текста PaddleOCR."""

import re
from datetime import date
from decimal import Decimal

from regs_upd import UPDDataExtractor


class FactDataExtractor(UPDDataExtractor):
    """Те же методы get_* и 11 полей extract_all, что у счёта и УПД.

    Общие правила итогов, счетов и распределения реквизитов по сторонам
    наследуются от УПД. Здесь уточняются особенности OCR счёта-фактуры.
    """

    _ROLES = r"продавец|поставщик|покупатель|покупател(?=[оo0]{3})|заказчик"
    _ROLE_BY_LABEL = {**UPDDataExtractor._ROLE_BY_LABEL, "покупател": "buyer"}
    _ROLE_END = rf"""(?=\W|$|(?:{UPDDataExtractor._ORG_PREFIX})(?=[ \t«"']))"""
    _NAME_LABEL = re.compile(
        rf"(?im)(?:^[ \t]*|(?<=\t)|(?<= {{2}}))(?P<column>{_ROLES}){_ROLE_END}[ \t.:]*"
        rf"|(?<!\S)(?P<inline>{_ROLES})[ \t]*:[ \t]*"
    )
    _INN_LABEL = re.compile(
        r"(?i)\bинн(?:[ \t]*(?:/|и)[ \t]*[кkж]пп)?[ \t]+"
        r"(?P<role>продавца|поставщика|покупателя|заказчика)"
        r"(?![а-яёa-z])[ \t]*:?"
    )
    _HEADER_END = re.compile(
        r"(?im)^[ \t]*(?:идентификатор[ \t]+государственного[ \t]+контракта|"
        r"на[ин]менование[ \t]+товара|код[ \t]+товара|"
        r"руководитель|основание[ \t]+передачи)\b"
    )
    _DOCUMENT = re.compile(
        r"(?im)^[ \t]*сч[её]т[-– ]фактура[ \t]*(?:№|N(?:o|\.)?)\s*"
        r"(?=[a-zа-яё0-9/-]*[0-9])[a-zа-яё0-9][a-zа-яё0-9/-]*\s+"
        r"(?:[оo][тt]\s*)?[\"«“]?\s*(?P<day>[0-9]{1,2})[\"»”]?"
        r"(?:\s+(?P<month_word>[а-яё]+)\s+"
        r"|[./-](?P<month_number>[0-9]{1,2})[./-])(?P<year>[0-9]{4})(?![0-9])"
    )
    _MONTH_CORRECTIONS = {"янбаря": "января"}

    _VAT_RATE = re.compile(r"(?<![\w,./-])([0-9]{1,3})(?:[,.]00)?[ \t]*%")
    # Без знака % ставка допустима только в последовательности ячеек
    # «стоимость без налога — без акциза — ставка — НДС — стоимость с налогом».
    _VAT_ROW = re.compile(
        rf"(?i)(?<![\w,./-])(?P<net>{UPDDataExtractor._MONEY})\s+"
        r"без\s+акциз[а]?\s+(?P<rate>[0-9]{1,3})(?:[,.]00)?[ \t]*%?\s+"
        rf"(?P<tax>{UPDDataExtractor._MONEY})\s+"
        rf"(?P<total>{UPDDataExtractor._MONEY})(?=\s|$)"
    )

    @classmethod
    def _document_date(cls, match: re.Match[str] | None) -> str | None:
        """Дата только из заголовка документа, с проверкой календаря."""
        if not match:
            return None
        try:
            if match["month_number"]:
                month = int(match["month_number"])
            else:
                word = match["month_word"].lower()
                month = cls._MONTHS.index(cls._MONTH_CORRECTIONS.get(word, word)) + 1
            return date(int(match["year"]), month, int(match["day"])).strftime(
                "%d.%m.%Y"
            )
        except ValueError:
            return None

    @classmethod
    def _read_names(cls, fragment: str, count: int) -> list[str]:
        """Названия в одном или двух столбцах, с сохранением вложенных кавычек."""
        for pattern in (cls._NAME_END, cls._INN_LABEL):
            stop = pattern.search(fragment)
            if stop:
                fragment = fragment[: stop.start()]

        names = []
        for row in fragment.splitlines():
            if count > 1:
                parts = re.split(r"\t+| {2,}|\s*\|\s*", row)
                if len(parts) == 1:
                    parts = cls._ORG_COLUMN.split(row)
            else:
                parts = [row]
            for part in parts:
                name = cls._FORM_FIELD_NUMBER.sub("", part).strip(" \t|:;,")
                if not any(char.isalpha() for char in name):
                    continue
                prefix = cls._OOO_PREFIX.match(name)
                if prefix:
                    name = "ООО " + name[prefix.end() :].lstrip()
                name = re.sub(r"^(АО|ПАО|ОАО|ЗАО)(?=[«\"'])", r"\1 ", name, flags=re.I)
                names.append(name)
                if len(names) == count:
                    return names
        return names

    def get_nds_procent(self, text: str) -> int | None:
        """Единая ставка из таблицы; разные ставки возвращают None."""
        start = self._HEADER_END.search(text)
        end = self._TOTAL_LABEL.search(
            text.lower().translate(self._TOTAL_LABEL_LETTERS)
        )
        if not start or not end or start.end() >= end.start():
            return None

        table = text[start.end() : end.start()]
        rates = {
            int(rate) for rate in self._VAT_RATE.findall(table) if int(rate) <= 100
        }
        if self._NO_VAT.search(table):
            rates.add(0)
        for row in self._VAT_ROW.finditer(table):
            net, tax, total = (self._money(row[key]) for key in ("net", "tax", "total"))
            rate = int(row["rate"])
            if (
                net > 0
                and rate <= 100
                and net + tax == total
                and abs(net * rate / 100 - tax) <= Decimal("0.01")
            ):
                rates.add(rate)
        return next(iter(rates)) if len(rates) == 1 else None

    def extract_all(self, text: str) -> dict[str, str | int | float | list[str] | None]:
        """Собирает реквизиты счёта-фактуры в общем формате приложения."""
        return super().extract_all(text)
