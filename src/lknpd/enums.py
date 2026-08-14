"""Перечисления, соответствующие значениям API lknpd.nalog.ru."""

from __future__ import annotations

from enum import StrEnum

__all__ = [
    "BuyerType",
    "CancelComment",
    "IncomeType",
    "PaymentType",
    "ReceiptType",
    "SortBy",
]


class PaymentType(StrEnum):
    """Способ расчёта, поле ``paymentType`` в чеке."""

    CASH = "CASH"
    ACCOUNT = "ACCOUNT"


class IncomeType(StrEnum):
    """Тип покупателя, поле ``client.incomeType``."""

    FROM_INDIVIDUAL = "FROM_INDIVIDUAL"
    FROM_LEGAL_ENTITY = "FROM_LEGAL_ENTITY"
    FROM_FOREIGN_AGENCY = "FROM_FOREIGN_AGENCY"


class BuyerType(StrEnum):
    """Фильтр по типу покупателя в списке доходов."""

    PERSON = "PERSON"
    COMPANY = "COMPANY"
    FOREIGN_AGENCY = "FOREIGN_AGENCY"


class ReceiptType(StrEnum):
    """Фильтр по состоянию чека в списке доходов."""

    REGISTERED = "REGISTERED"
    CANCELLED = "CANCELLED"


class CancelComment(StrEnum):
    """Причина аннулирования чека.

    Значение уходит в API как есть — это русский текст, а не код.
    """

    MISTAKE = "Чек сформирован ошибочно"
    REFUND = "Возврат средств"


class SortBy(StrEnum):
    """Сортировка списка доходов."""

    OPERATION_TIME_ASC = "operation_time:asc"
    OPERATION_TIME_DESC = "operation_time:desc"
    TOTAL_AMOUNT_ASC = "total_amount:asc"
    TOTAL_AMOUNT_DESC = "total_amount:desc"
