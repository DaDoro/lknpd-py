"""Налоги, задолженности и налоговый вычет."""

from __future__ import annotations

from typing import Any

from lknpd.models.tax import TaxBonus, TaxCharge, TaxDebts, TaxRecord
from lknpd.resources.base import BaseResource

__all__ = ["TaxResource", "TaxpayerResource"]


def _as_list(data: Any, key: str) -> list[Any]:
    """Достаёт список из ответа, который может быть массивом или объектом.

    ФНС отдаёт коллекции то голым массивом, то обёрткой вида
    ``{"items": [...]}`` / ``{"content": [...]}``.
    """
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for candidate in (key, "items", "content", "records"):
            value = data.get(candidate)
            if isinstance(value, list):
                return value
    return []


class TaxResource(BaseResource):
    """Раздел «Налоги»."""

    async def get(self) -> TaxRecord:
        """Возвращает сводку по налогу к уплате — ``GET /taxes``."""
        data = await self._transport.get_json("/taxes", context="налог к уплате")
        return self._parse(TaxRecord, data, context="налог к уплате")

    async def payments(
        self, *, oktmo: str | None = None, only_paid: bool = False
    ) -> list[TaxCharge]:
        """Возвращает начисления к оплате — ``POST /taxes/payments``.

        Эндпоинт принимает POST, а не GET: на GET живой API отвечает 405,
        параметры фильтра идут телом запроса.

        Args:
            oktmo: Код региона. ``None`` — по всем регионам.
            only_paid: Вернуть только оплаченные начисления.
        """
        data = await self._transport.post_json(
            "/taxes/payments",
            json={"oktmo": oktmo, "onlyPaid": only_paid},
            context="начисления по налогу",
        )
        return [
            self._parse(TaxCharge, item, context="начисления по налогу")
            for item in _as_list(data, "payments")
        ]

    async def history(self, *, oktmo: str | None = None) -> list[TaxCharge]:
        """Возвращает историю начислений — ``POST /taxes/history``.

        Args:
            oktmo: Код региона. ``None`` — по всем регионам.
        """
        data = await self._transport.post_json(
            "/taxes/history", json={"oktmo": oktmo}, context="история платежей"
        )
        return [
            self._parse(TaxCharge, item, context="история платежей")
            for item in _as_list(data, "history")
        ]


class TaxpayerResource(BaseResource):
    """Раздел «Налогоплательщик»: задолженность и вычет.

    ИНН в пути не участвует — он берётся из access-токена.
    """

    async def debts(self) -> TaxDebts:
        """Возвращает сведения о задолженности — ``GET /taxpayer/debts``."""
        data = await self._transport.get_json("/taxpayer/debts", context="задолженность по налогу")
        return self._parse(TaxDebts, data, context="задолженность по налогу")

    async def bonus(self) -> TaxBonus:
        """Возвращает остаток налогового вычета — ``GET /taxpayer/bonus``."""
        data = await self._transport.get_json("/taxpayer/bonus", context="налоговый вычет")
        return self._parse(TaxBonus, data, context="налоговый вычет")
