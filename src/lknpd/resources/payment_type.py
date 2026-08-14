"""Способы получения оплаты, сохранённые в кабинете."""

from __future__ import annotations

from lknpd.models.payment import PaymentTypeItem, PaymentTypeTable
from lknpd.resources.base import BaseResource

__all__ = ["PaymentTypeResource"]


class PaymentTypeResource(BaseResource):
    """Раздел «Способы оплаты»."""

    async def table(self) -> PaymentTypeTable:
        """Возвращает список сохранённых способов оплаты — ``GET /payment-type/table``."""
        data = await self._transport.get_json("/payment-type/table", context="способы оплаты")
        # Ответ может прийти голым массивом — приводим к единой обёртке.
        payload = {"items": data} if isinstance(data, list) else data
        return self._parse(PaymentTypeTable, payload, context="способы оплаты")

    async def favorite(self) -> PaymentTypeItem | None:
        """Возвращает основной способ оплаты.

        Отдельного эндпоинта у ФНС нет (``/payment-type/favorite`` отвечает
        404), поэтому основной способ выбирается из общего перечня по флагу
        ``favorite``.

        Returns:
            Способ оплаты или ``None``, если основной не выбран.
        """
        return (await self.table()).favorite
