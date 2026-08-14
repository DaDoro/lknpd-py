"""Модели доходов и чеков."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal

from pydantic import ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from lknpd.enums import CancelComment, IncomeType, PaymentType
from lknpd.models.base import ApiDateTime, LknpdModel, Money, Quantity, RequestModel
from lknpd.utils.money import MoneyLike, line_total, quantize_money, to_money

__all__ = [
    "CancelIncomeRequest",
    "CanceledIncome",
    "CancellationInfo",
    "IncomeClient",
    "IncomeItem",
    "IncomeList",
    "IncomeListItem",
    "IncomeRequest",
    "IncomeSummary",
    "NewIncome",
    "ServiceItem",
]


class IncomeItem:
    """Позиция чека, задаваемая пользователем библиотеки.

    Обычный класс, а не Pydantic-модель: суммы считаются через
    :mod:`lknpd.utils.money`, который намеренно отвергает ``float``, тогда как
    Pydantic по умолчанию молча привёл бы его к ``Decimal``.
    """

    __slots__ = ("_amount", "_quantity", "name")

    def __init__(self, name: str, amount: MoneyLike, quantity: MoneyLike = 1) -> None:
        """
        Args:
            name: Наименование услуги или товара.
            amount: Цена за единицу. ``Decimal``, ``int`` или строка.
            quantity: Количество.

        Raises:
            TypeError: Передан ``float``.
            ValueError: Пустое наименование либо неположительная сумма/количество.
        """
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Наименование позиции не может быть пустым")

        unit_price = quantize_money(amount)
        if unit_price <= 0:
            raise ValueError(f"Цена позиции должна быть положительной, получено {unit_price}")

        qty = to_money(quantity)
        if qty <= 0:
            raise ValueError(f"Количество должно быть положительным, получено {qty}")

        self.name = cleaned
        self._amount = unit_price
        self._quantity = qty

    @property
    def amount(self) -> Decimal:
        """Округлённая цена за единицу."""
        return self._amount

    @property
    def quantity(self) -> Decimal:
        return self._quantity

    @property
    def total(self) -> Decimal:
        """Стоимость позиции: цена × количество."""
        return line_total(self._amount, self._quantity)

    def __repr__(self) -> str:
        return f"IncomeItem(name={self.name!r}, amount={self._amount}, quantity={self._quantity})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, IncomeItem):
            return NotImplemented
        return (
            self.name == other.name
            and self._amount == other._amount
            and self._quantity == other._quantity
        )


class IncomeClient(RequestModel):
    """Блок ``client`` в теле чека — сведения о покупателе.

    Для физлица все поля, кроме ``income_type``, остаются ``None`` — именно
    такой вид ждёт ФНС.
    """

    contact_phone: str | None = None
    display_name: str | None = None
    inn: str | None = None
    income_type: IncomeType = IncomeType.FROM_INDIVIDUAL

    @classmethod
    def individual(cls) -> IncomeClient:
        """Покупатель — физическое лицо."""
        return cls()

    @classmethod
    def legal_entity(cls, *, name: str, inn: str) -> IncomeClient:
        """Покупатель — юридическое лицо или ИП. ИНН обязателен."""
        if not inn.strip():
            raise ValueError("Для юридического лица ИНН обязателен")
        return cls(
            display_name=name.strip(),
            inn=inn.strip(),
            income_type=IncomeType.FROM_LEGAL_ENTITY,
        )

    @classmethod
    def foreign_agency(cls, *, name: str) -> IncomeClient:
        """Покупатель — иностранная организация."""
        return cls(display_name=name.strip(), income_type=IncomeType.FROM_FOREIGN_AGENCY)


class ServiceItem(RequestModel):
    """Позиция чека — используется и в теле запроса, и при разборе ответов.

    ``extra="forbid"`` унаследован от :class:`RequestModel`, но в ответах ФНС у
    позиций встречаются дополнительные поля, поэтому здесь они разрешены.
    """

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="allow",
    )

    name: str
    amount: Money
    quantity: Quantity


class IncomeRequest(RequestModel):
    """Тело ``POST /income``.

    Порядок и состав полей повторяют запрос веб-кабинета ФНС.
    """

    payment_type: PaymentType = PaymentType.CASH
    ignore_max_total_income_restriction: bool = False
    client: IncomeClient = Field(default_factory=IncomeClient)
    request_time: datetime
    operation_time: datetime
    services: list[ServiceItem]
    total_amount: Money

    @field_validator("services")
    @classmethod
    def _services_not_empty(cls, value: list[ServiceItem]) -> list[ServiceItem]:
        if not value:
            raise ValueError("Чек должен содержать хотя бы одну позицию")
        return value


class NewIncome(LknpdModel):
    """Ответ на успешную регистрацию дохода."""

    approved_receipt_uuid: str

    @property
    def id(self) -> str:
        """Псевдоним ``approved_receipt_uuid`` — он же идентификатор чека."""
        return self.approved_receipt_uuid


class CancellationInfo(LknpdModel):
    """Сведения об аннулировании чека."""

    operation_time: ApiDateTime | None = None
    register_time: ApiDateTime | None = None
    tax_period_id: int | None = None
    comment: str | None = None

    @property
    def comment_type(self) -> CancelComment | None:
        """Причина аннулирования как перечисление, если она распознана."""
        if self.comment is None:
            return None
        try:
            return CancelComment(self.comment)
        except ValueError:
            # ФНС может вернуть произвольный текст — сырое значение в `comment`.
            return None


class CanceledIncome(LknpdModel):
    """Ответ на ``POST /cancel``."""

    approved_receipt_uuid: str | None = None
    name: str | None = None
    operation_time: ApiDateTime | None = None
    request_time: ApiDateTime | None = None
    payment_type: str | None = None
    partner_code: str | None = None
    total_amount: Money | None = None
    cancellation_info: CancellationInfo | None = None
    source_device_id: str | None = None


class IncomeListItem(LknpdModel):
    """Элемент списка доходов."""

    approved_receipt_uuid: str | None = None
    name: str | None = None
    operation_time: ApiDateTime | None = None
    request_time: ApiDateTime | None = None
    register_time: ApiDateTime | None = None
    payment_type: str | None = None
    partner_code: str | None = None
    total_amount: Money | None = None
    cancellation_info: CancellationInfo | None = None
    client_display_name: str | None = None
    client_inn: str | None = None
    inn: str | None = None
    source_device_id: str | None = None
    services: list[ServiceItem] = Field(default_factory=list)

    @property
    def is_cancelled(self) -> bool:
        """Аннулирован ли чек."""
        return self.cancellation_info is not None


class IncomeList(LknpdModel):
    """Страница списка доходов — ``GET /incomes``."""

    content: list[IncomeListItem] = Field(default_factory=list)
    current_page: int | None = None
    total_pages: int | None = None
    has_more: bool | None = None

    def __iter__(self) -> Iterator[IncomeListItem]:  # type: ignore[override]
        """Итерация по элементам страницы, а не по полям модели.

        Сознательное отступление от Pydantic: страница списка полезнее как
        коллекция чеков. Для полей модели используйте ``model_dump()``.
        """
        return iter(self.content)

    def __len__(self) -> int:
        return len(self.content)


class IncomeSummary(LknpdModel):
    """Агрегат по доходам за период — ``GET /incomes/summary``.

    Состав полей снят с ответа живого API.
    """

    total_amount: Money | None = None
    total_receipts: int | None = None
    total_canceled_receipts: int | None = None
    total_canceled_amount: Money | None = None
    total_taxes: Money | None = None
    total_canceled_taxes: Money | None = None
    used_tax_deduction: Money | None = None
    canceled_tax_deduction: Money | None = None
    total_taxes_to_pay: Money | None = None

    @property
    def active_receipts(self) -> int | None:
        """Число действующих чеков: зарегистрированные минус аннулированные."""
        if self.total_receipts is None:
            return None
        return self.total_receipts - (self.total_canceled_receipts or 0)


class CancelIncomeRequest(RequestModel):
    """Тело ``POST /cancel``."""

    receipt_uuid: str
    comment: str
    operation_time: datetime
    request_time: datetime
    partner_code: str | None = None
