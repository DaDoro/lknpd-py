"""Печатные формы чеков.

Пути включают ИНН пользователя: ``/receipt/{inn}/{uuid}/json`` и
``/receipt/{inn}/{uuid}/print``. ИНН берётся из профиля после авторизации.
"""

from __future__ import annotations

from lknpd.models.receipt import Receipt
from lknpd.resources.base import BaseResource

__all__ = ["ReceiptResource"]


class ReceiptResource(BaseResource):
    """Раздел «Чеки»."""

    async def _base_path(self, receipt_uuid: str) -> str:
        inn = await self._require_inn()
        return f"/receipt/{inn}/{receipt_uuid}"

    async def print_url(self, receipt_uuid: str) -> str:
        """Возвращает публичную ссылку на печатную форму чека.

        Ссылку можно передать покупателю: она открывается без авторизации.
        """
        path = await self._base_path(receipt_uuid)
        base = self._transport.config.base_url.rstrip("/")
        return f"{base}{path}/print"

    async def json(self, receipt_uuid: str) -> Receipt:
        """Возвращает данные чека — ``GET /receipt/{inn}/{uuid}/json``."""
        path = await self._base_path(receipt_uuid)
        data = await self._transport.get_json(f"{path}/json", context="данные чека")
        return self._parse(Receipt, data, context="данные чека")

    async def download_print(self, receipt_uuid: str) -> bytes:
        """Скачивает печатную форму чека (PDF) как байты."""
        path = await self._base_path(receipt_uuid)
        return await self._transport.get_bytes(f"{path}/print", context="печатная форма чека")
