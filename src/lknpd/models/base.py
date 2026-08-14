"""Базовые классы моделей.

API отдаёт camelCase, в Python используется snake_case — преобразование делает
``alias_generator``. Неизвестные поля не отбрасываются и не роняют разбор:
ФНС периодически добавляет их без предупреждения, и терять данные молча хуже,
чем сохранить их в ``model_extra``.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, PlainSerializer
from pydantic.alias_generators import to_camel

from lknpd.utils.dt import parse_api_datetime
from lknpd.utils.money import to_money

__all__ = ["ApiDateTime", "LknpdModel", "Money", "Quantity", "RequestModel"]


def _validate_api_datetime(value: Any) -> Any:
    """Разбирает строковые даты ФНС, остальное отдаёт Pydantic как есть."""
    if isinstance(value, str):
        return parse_api_datetime(value)
    return value


def _validate_money(value: Any) -> Any:
    """Приводит суммы к Decimal.

    В ответах ФНС суммы приходят как JSON-числа, которые Python читает как
    ``float``. Конвертация идёт через строку, иначе двоичная погрешность
    попадает в Decimal.
    """
    if isinstance(value, float):
        return Decimal(repr(value))
    if isinstance(value, str | int | Decimal):
        return to_money(value)
    return value


#: Дата из ответа API: терпима к суффиксу ``Z`` и отсутствию зоны.
ApiDateTime = Annotated[datetime, BeforeValidator(_validate_api_datetime)]

#: Денежная сумма: в Python — ``Decimal``, на проводе — JSON-число.
Money = Annotated[
    Decimal,
    BeforeValidator(_validate_money),
    PlainSerializer(float, return_type=float, when_used="json"),
]


def _serialize_quantity(value: Decimal) -> int | float:
    """Сериализует количество числом, а не строкой.

    По умолчанию Pydantic выводит ``Decimal`` в JSON строкой (``"3"``), а ФНС
    ожидает число. Целые количества отдаются как ``int``, чтобы в теле запроса
    было ``3``, а не ``3.0``.
    """
    if value == value.to_integral_value():
        return int(value)
    return float(value)


#: Количество в позиции чека: ``Decimal`` в Python, JSON-число на проводе.
Quantity = Annotated[
    Decimal,
    BeforeValidator(_validate_money),
    PlainSerializer(_serialize_quantity, return_type=int | float, when_used="json"),
]


class LknpdModel(BaseModel):
    """Базовая модель ответа API."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="allow",
        frozen=True,
        ser_json_timedelta="float",
    )


class RequestModel(BaseModel):
    """Базовая модель тела запроса.

    В отличие от ответов, лишние поля запрещены: опечатка в имени параметра
    должна падать здесь, а не молча уходить в ФНС и отклоняться там.
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="forbid",
    )

    def to_payload(self) -> dict[str, Any]:
        """Сериализует тело запроса в JSON-совместимый словарь.

        ``by_alias`` возвращает camelCase, ``mode="json"`` разворачивает
        ``Decimal`` в числа и ``datetime`` в ISO-строки. ``None`` сохраняются:
        ФНС ожидает явные ``null`` в блоке ``client``.
        """
        return self.model_dump(by_alias=True, mode="json")
