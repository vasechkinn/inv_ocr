import re
from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal
from typing import TypeVar

from .invoice import InvoiceDataExtractor


_Value = TypeVar("_Value")


class UPDDataExtractor:
    """Извлекает реквизиты УПД из построчного текста OCR."""

    _ROLES = r"продавец|поставщик|покупатель|заказчик"
    _ROLE_BY_LABEL = {
        "продавец": "provider",
        "продавца": "provider",
        "поставщик": "provider",
        "поставщика": "provider",
        "покупатель": "buyer",
        "покупателя": "buyer",
        "заказчик": "buyer",
        "заказчика": "buyer",
    }
    _NAME_LABEL = re.compile(
        rf"(?im)(?:^[ \t]*|(?<=\t)|(?<= {2}))(?P<column>{_ROLES})\b[ \t]*:?"
        rf"|(?<!\S)(?P<inline>{_ROLES})[ \t]*:"
    )
    _INN_LABEL = re.compile(
        r"(?i)\bинн(?:[ \t]*(?:/|и)[ \t]*[кkж]пп)?[ \t]+"
        r"(?P<role>продавца|поставщика|покупателя|заказчика)\b[ \t]*:?"
    )
    _INN_VALUE = re.compile(
        r"[ \t\r\n|]*(?P<inn>[0-9]+|[-–—])"
        r"(?:[ \t\r\n]*/[ \t\r\n]*(?:[0-9]+|[-–—]))?"
        r"(?=[ \t\r\n|(),;]|$)"
    )
    _HEADER_END = re.compile(
        r"(?im)^[ \t]*(?:наименование[ \t]*товара|код[ \t]+товара|"
        r"руководитель|основание[ \t]+передачи)\b"
    )
    _NAME_END = re.compile(
        r"(?im)(?:^[ \t]*|(?<!\S)(?=\S+[ \t]*:))"
        r"(?:адрес|статус|инн|кпп|валюта|грузоотправитель|грузополучатель|р/с|расч[её]тный\s+сч[её]т)\b"
    )
    _ORG_PREFIX = r"[оo0]{3}|ип|пао|оао|зао|ао|нко|гуп|муп"
    _ORG_COLUMN = re.compile(
        rf"""(?<=[ \t])(?=(?:{_ORG_PREFIX})(?=[ \t«"']))""", re.IGNORECASE
    )
    _OOO_PREFIX = re.compile(r"^[оo0]{3}(?=\s|[«\"']|[а-яё])", re.IGNORECASE)
    _FORM_FIELD_NUMBER = re.compile(r"\s*(?:\(\d+[а-яa-z0-9 ]*\)|\[\d+\])\s*$", re.I)
    _PERSON_NAME = re.compile(
        r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?[ \t]+"
        r"(?:[А-ЯЁ]\.[ \t]*[А-ЯЁ]\.|[А-ЯЁ][а-яё]+[ \t]+[А-ЯЁ][а-яё]+)"
    )
    _ACCOUNT_LABEL = r"(?:р/с|расч[её]тный[ \t]+сч[её]т|сч[её]т[ \t]*№)"
    _ACCOUNT_NUMBER = (
        r"[ \t]*:?[ \t\n\r]*(?P<account>(?:[0-9][ -]?){19}[0-9])(?![ -]?[0-9])"
    )
    _ACCOUNT = re.compile(rf"(?i)\b{_ACCOUNT_LABEL}{_ACCOUNT_NUMBER}")
    _PROVIDER_ACCOUNT = re.compile(
        rf"(?i)\b{_ACCOUNT_LABEL}[ \t]+(?:продавца|поставщика){_ACCOUNT_NUMBER}"
    )

    _MONTHS = (
        "января февраля марта апреля мая июня июля августа сентября октября ноября декабря"
    ).split()
    _DOCUMENT = re.compile(
        r"(?im)^[ \t]*(?:сч[её]т[-– ]фактура|упд|универсальный\s+передаточный\s+документ)"
        r"[ \t]*(?:№|N(?:o|\.)?)\s*"
        r"(?=[a-zа-яё0-9/-]*[0-9])[a-zа-яё0-9][a-zа-яё0-9/-]*\s+(?:[оo][тt]\s*)?"
        r"(?P<day>[0-9]{1,2})(?:\s+(?P<month_word>[а-яё]+)\s+"
        r"|[./-](?P<month_number>[0-9]{1,2})[./-])(?P<year>[0-9]{4})(?![0-9])"
    )

    _TOTAL_LABEL_LETTERS = str.maketrans("abcehkmoprtxy", "авсенкморгтху")
    _TOTAL_LABEL = re.compile(
        r"(?m)^[ \t]*всего[ \t]+к[ \t]+оплате\b[ \t]*(?:\(\d+\))?[ \t]*[:–-]?"
    )
    _VAT_RATE = re.compile(r"(?<![\d,./])([0-9]{1,3})[ \t]*%")
    _NO_VAT = re.compile(r"(?i)\bбез\s+ндс\b")
    _MONEY = r"(?:[0-9]{1,3}(?:[ ,.\u00a0\u202f][0-9]{3})+|[0-9]+)[,.][0-9]{2}"
    _TOTALS = re.compile(
        rf"\s*(?P<net>{_MONEY})\s+[xх]\s+(?P<tax>{_MONEY})\s+"
        rf"(?P<total>{_MONEY})(?=\s|$)",
        re.IGNORECASE,
    )

    @classmethod
    def _header(cls, text: str) -> str:
        end = cls._HEADER_END.search(text)
        return text[: end.start()] if end else text

    @staticmethod
    def _labeled_values(
        text: str,
        labels: re.Pattern[str],
        read_values: Callable[[str, int], list[_Value]],
    ) -> Iterator[tuple[re.Match[str], _Value]]:
        matches = list(labels.finditer(text))
        pending = []
        for index, label in enumerate(matches):
            pending.append(label)
            has_next = index + 1 < len(matches)
            end = matches[index + 1].start() if has_next else len(text)
            fragment = text[label.end() : end]
            if has_next and not fragment.strip(" \t\r\n|"):
                continue

            values = read_values(fragment, len(pending))
            if len(values) == len(pending):
                yield from zip(pending, values, strict=True)
            elif len(pending) > 1:
                inline_values = read_values(fragment.partition("\n")[0], 1)
                if inline_values:
                    yield label, inline_values[0]
            pending.clear()

    @classmethod
    def _read_names(cls, fragment: str, count: int) -> list[str]:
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
                    tail = name[prefix.end() :].strip()
                    if tail.startswith(("«", '"', "'")) or tail.endswith(
                        ("»", '"', "'")
                    ):
                        tail = "«" + tail.strip("«»\"'").strip() + "»"
                    name = f"ООО {tail}".strip()
                names.append(name)
                if len(names) == count:
                    return names
        return names

    @classmethod
    def _party_names(cls, header: str) -> dict[str, str]:
        names = {}
        for label, name in cls._labeled_values(
            header, cls._NAME_LABEL, cls._read_names
        ):
            role = cls._ROLE_BY_LABEL[(label["column"] or label["inline"]).lower()]
            names.setdefault(role, name)
        return names

    @classmethod
    def _read_inn_numbers(cls, fragment: str, count: int) -> list[str]:
        values = []
        position = 0
        for _ in range(count):
            match = cls._INN_VALUE.match(fragment, position)
            if not match:
                break
            values.append(match["inn"])
            position = match.end()
        return values

    @classmethod
    def _party_inns(cls, header: str) -> dict[str, str]:
        inns = {}
        for label, inn in cls._labeled_values(
            header, cls._INN_LABEL, cls._read_inn_numbers
        ):
            if inn.isdecimal() and len(inn) in (10, 12):
                role = cls._ROLE_BY_LABEL[label["role"].lower()]
                inns.setdefault(role, inn)
        return inns

    @classmethod
    def _document_date(cls, match: re.Match[str] | None) -> str | None:
        if not match:
            return None
        try:
            month = (
                int(match["month_number"])
                if match["month_number"]
                else cls._MONTHS.index(match["month_word"].lower()) + 1
            )
            return date(int(match["year"]), month, int(match["day"])).strftime(
                "%d.%m.%Y"
            )
        except ValueError:
            return None

    @staticmethod
    def _money(raw: str) -> Decimal:
        return Decimal(re.sub(r"\D", "", raw[:-3]) + "." + raw[-2:])

    @classmethod
    def _read_totals(cls, text: str) -> dict[str, Decimal]:
        lines = text.splitlines()
        for index, line in enumerate(lines):
            label = cls._TOTAL_LABEL.match(
                line.lower().translate(cls._TOTAL_LABEL_LETTERS)
            )
            if not label:
                continue
            fragment = "\n".join([line[label.end() :], *lines[index + 1 : index + 6]])
            match = cls._TOTALS.match(fragment)
            if match:
                values = {
                    key: cls._money(raw) for key, raw in match.groupdict().items()
                }
                if values["net"] + values["tax"] == values["total"]:
                    return values
        return {}

    @staticmethod
    def _format_sum(value: Decimal | None) -> str | None:
        return format(value, ".2f").replace(".", ",") if value is not None else None

    def get_num_account(self, text: str) -> list[str]:
        """Найденные 20-значные банковские счета."""
        return InvoiceDataExtractor().get_num_account(text)

    def get_data(self, text: str) -> str | None:
        """Дата из заголовка в формате ДД.ММ.ГГГГ."""
        return self._document_date(self._DOCUMENT.search(self._header(text)))

    def get_provider_name(self, text: str) -> str | None:
        """Название продавца или поставщика."""
        return self._party_names(self._header(text)).get("provider")

    def get_provider_inn(self, text: str) -> str | None:
        """ИНН продавца или поставщика."""
        return self._party_inns(self._header(text)).get("provider")

    def get_provider_num_account(self, text: str) -> str | None:
        """Расчётный счёт с подписью продавца или в его блоке."""
        header = self._header(text)
        explicit = self._PROVIDER_ACCOUNT.search(header)
        if explicit:
            return re.sub(r"\D", "", explicit["account"])
        labels = list(self._NAME_LABEL.finditer(header))
        for index, label in enumerate(labels):
            role = self._ROLE_BY_LABEL[(label["column"] or label["inline"]).lower()]
            if role == "provider":
                end = (
                    labels[index + 1].start()
                    if index + 1 < len(labels)
                    else len(header)
                )
                match = self._ACCOUNT.search(header, label.end(), end)
                if match:
                    return re.sub(r"\D", "", match["account"])
        return None

    def get_buyer_name(self, text: str) -> str | None:
        """Название покупателя или заказчика."""
        name = self._party_names(self._header(text)).get("buyer")
        return name if name and not self._PERSON_NAME.fullmatch(name) else None

    def get_buyer_inn(self, text: str) -> str | None:
        """ИНН покупателя или заказчика."""
        return self._party_inns(self._header(text)).get("buyer")

    def get_fio_buyer(self, text: str) -> str | None:
        """ФИО из поля покупателя-физлица."""
        name = self._party_names(self._header(text)).get("buyer")
        return name if name and self._PERSON_NAME.fullmatch(name) else None

    def get_nds_procent(self, text: str) -> int | None:
        """Единая ставка НДС из таблицы."""
        table_start = self._HEADER_END.search(text)
        total_label = self._TOTAL_LABEL.search(
            text.lower().translate(self._TOTAL_LABEL_LETTERS)
        )
        if (
            not table_start
            or not total_label
            or table_start.end() >= total_label.start()
        ):
            return InvoiceDataExtractor().get_nds_procent(text)
        table = text[table_start.end() : total_label.start()]
        rates = {
            int(rate) for rate in self._VAT_RATE.findall(table) if int(rate) <= 100
        }
        if self._NO_VAT.search(table):
            rates.add(0)
        return next(iter(rates)) if len(rates) == 1 else None

    def get_nds_sum(self, text: str) -> float | None:
        """Общая сумма НДС."""
        value = self._read_totals(text).get("tax")
        return float(value) if value is not None else None

    def get_summa(self, text: str) -> str | None:
        """Итоговая сумма к оплате с НДС."""
        return self._format_sum(self._read_totals(text).get("total"))

    def extract_all(self, text: str) -> dict[str, str | int | float | list[str] | None]:
        """Собирает реквизиты УПД для проверки на распознанном тексте."""
        return {
            "accounts_20": self.get_num_account(text),
            "date": self.get_data(text),
            "summa": self.get_summa(text),
            "nds_percent": self.get_nds_procent(text),
            "nds_sum": self.get_nds_sum(text),
            "provider_inn": self.get_provider_inn(text),
            "provider_account": self.get_provider_num_account(text),
            "provider_name": self.get_provider_name(text),
            "buyer_inn": self.get_buyer_inn(text),
            "buyer_fio": self.get_fio_buyer(text),
            "buyer_name": self.get_buyer_name(text),
        }
