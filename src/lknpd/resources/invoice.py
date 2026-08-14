"""Счета на оплату.

Счёт — выставленное покупателю требование оплаты. Чек по нему формируется
отдельно, после поступления денег: ``api.income.create(...)``.

Поддерживается только создание. Списка счетов, получения по идентификатору и
аннулирования в API нет — ``GET /invoice`` отвечает 405.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

from lknpd.enums import PaymentType
from lknpd.models.income import IncomeClient, IncomeItem, ServiceItem
from lknpd.models.invoice import InvoiceRequest, NewInvoice
from lknpd.resources.base import BaseResource
from lknpd.utils.dt import now_local, to_api_datetime
from lknpd.utils.money import MoneyLike, calc_total

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["InvoiceResource"]


class InvoiceResource(BaseResource):
    """Раздел «Счета»."""

    async def create(
        self,
        name: str,
        amount: MoneyLike,
        *,
        quantity: MoneyLike = 1,
        operation_time: datetime | date | None = None,
        client: IncomeClient | None = None,
        payment_type: PaymentType = PaymentType.ACCOUNT,
    ) -> NewInvoice:
        """Выставляет счёт на одну позицию."""
        return await self.create_multiple(
            [IncomeItem(name=name, amount=amount, quantity=quantity)],
            operation_time=operation_time,
            client=client,
            payment_type=payment_type,
        )

    async def create_multiple(
        self,
        items: Sequence[IncomeItem],
        *,
        operation_time: datetime | date | None = None,
        client: IncomeClient | None = None,
        payment_type: PaymentType = PaymentType.ACCOUNT,
    ) -> NewInvoice:
        """Выставляет счёт на несколько позиций."""
        if not items:
            raise ValueError("Список позиций пуст — счёт создать нельзя")

        request = InvoiceRequest(
            payment_type=payment_type,
            client=client or IncomeClient.individual(),
            operation_time=to_api_datetime(operation_time),
            request_time=now_local(),
            services=[
                ServiceItem(name=i.name, amount=i.amount, quantity=i.quantity) for i in items
            ],
            total_amount=calc_total(item.total for item in items),
        )
        # Как и чек, счёт не повторяется автоматически: повтор по таймауту
        # выставил бы покупателю второй счёт.
        data = await self._transport.post_json(
            "/invoice",
            json=request.to_payload(),
            context="создание счёта",
            retryable=False,
        )
        return self._parse(NewInvoice, data, context="создание счёта")
