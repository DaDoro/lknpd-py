"""Модель печатной формы чека — ``GET /receipt/{inn}/{uuid}/json``."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator, Field

from lknpd.models.base import ApiDateTime, LknpdModel, Money
from lknpd.models.income import CancellationInfo, ServiceItem

__all__ = ["Receipt"]


def _as_lines(value: Any) -> Any:
    """Приводит описание к списку строк.

    ФНС отдаёт ``description`` массивом (у обычного чека — пустым), но по
    смыслу поля не исключён и одиночный текст, поэтому строка оборачивается
    в список, а не роняет разбор.
    """
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return value


#: Многострочное описание: на проводе — массив, изредка строка.
TextLines = Annotated[list[str], BeforeValidator(_as_lines)]


class Receipt(LknpdModel):
    """Данные зарегистрированного чека.

    Состав полей ФНС меняет чаще, чем в остальных ответах, поэтому все они
    необязательны, а нераспознанное сохраняется в ``model_extra``.
    """

    approved_receipt_uuid: str | None = None
    receipt_id: str | None = None
    name: str | None = None
    inn: str | None = None
    profession: str | None = None
    description: TextLines = Field(default_factory=list)
    operation_time: ApiDateTime | None = None
    request_time: ApiDateTime | None = None
    register_time: ApiDateTime | None = None
    payment_type: str | None = None
    partner_code: str | None = None
    partner_display_name: str | None = None
    partner_inn: str | None = None
    total_amount: Money | None = None
    tax_period_id: int | None = None
    client_display_name: str | None = None
    client_inn: str | None = None
    income_type: str | None = None
    cancellation_info: CancellationInfo | None = None
    source_device_id: str | None = None
    services: list[ServiceItem] = Field(default_factory=list)

    @property
    def is_cancelled(self) -> bool:
        return self.cancellation_info is not None
