"""Модели счетов на оплату.

Подтверждено только создание счёта (``POST /invoice``). Списка, получения по
идентификатору и аннулирования у ФНС нет: ``GET /invoice`` отвечает 405, а в
референсных клиентах эти операции объявлены нереализованными.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import Field

from lknpd.enums import PaymentType
from lknpd.models.base import LknpdModel, Money, RequestModel
from lknpd.models.income import IncomeClient, ServiceItem

__all__ = ["InvoiceRequest", "NewInvoice"]


class InvoiceRequest(RequestModel):
    """Тело ``POST /invoice``.

    Совпадает по составу с телом создания чека, кроме отсутствия
    ``paymentType`` в позициях.
    """

    payment_type: PaymentType = PaymentType.ACCOUNT
    ignore_max_total_income_restriction: bool = False
    client: IncomeClient = Field(default_factory=IncomeClient)
    request_time: datetime
    operation_time: datetime
    services: list[ServiceItem]
    total_amount: Money


class NewInvoice(LknpdModel):
    """Ответ на создание счёта."""

    id: str | int | None = None
    invoice_id: str | int | None = None

    @property
    def identifier(self) -> str | None:
        """Идентификатор счёта — ФНС называет поле по-разному в разных ответах."""
        value = self.invoice_id if self.invoice_id is not None else self.id
        return None if value is None else str(value)
