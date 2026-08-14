"""Модели способов оплаты, сохранённых в кабинете."""

from __future__ import annotations

from collections.abc import Iterator

from pydantic import Field

from lknpd.models.base import ApiDateTime, LknpdModel

__all__ = ["PaymentTypeItem", "PaymentTypeTable"]


class PaymentTypeItem(LknpdModel):
    """Сохранённый способ получения оплаты: счёт в банке или телефон для СБП."""

    id: int | None = None
    type: str | None = None
    bank_name: str | None = None
    bank_bik: str | None = None
    current_account: str | None = None
    correspondent_account: str | None = None
    phone: str | None = None
    favorite: bool | None = None
    created_at: ApiDateTime | None = None
    updated_at: ApiDateTime | None = None


class PaymentTypeTable(LknpdModel):
    """Перечень сохранённых способов оплаты — ``GET /payment-type/table``."""

    items: list[PaymentTypeItem] = Field(default_factory=list)

    def __iter__(self) -> Iterator[PaymentTypeItem]:  # type: ignore[override]
        """Итерация по способам оплаты, а не по полям модели."""
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    @property
    def favorite(self) -> PaymentTypeItem | None:
        """Способ оплаты, отмеченный основным."""
        return next((item for item in self.items if item.favorite), None)
