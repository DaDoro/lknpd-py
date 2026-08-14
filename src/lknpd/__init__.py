"""lknpd — асинхронный клиент неофициального API ФНС «Мой налог».

Библиотека автоматизирует отчётность самозанятого на lknpd.nalog.ru:
регистрацию доходов, аннулирование чеков, просмотр налогов и счетов.

    >>> import asyncio
    >>> from decimal import Decimal
    >>> from lknpd import LknpdClient
    >>>
    >>> async def main():
    ...     async with LknpdClient(inn="123456789012", password="...") as api:
    ...         income = await api.income.create("Услуги", Decimal("1500.00"))
    ...         print(income.approved_receipt_uuid)
"""

from __future__ import annotations

from lknpd.client import LknpdClient
from lknpd.config import ClientConfig
from lknpd.enums import (
    BuyerType,
    CancelComment,
    IncomeType,
    PaymentType,
    ReceiptType,
    SortBy,
)
from lknpd.exceptions import (
    LknpdAuthError,
    LknpdDuplicateRiskError,
    LknpdError,
    LknpdForbiddenError,
    LknpdNotFoundError,
    LknpdRateLimitError,
    LknpdResponseError,
    LknpdServerError,
    LknpdTransportError,
    LknpdValidationError,
)
from lknpd.idempotency import (
    IdempotencyGuard,
    IdempotencyRecord,
    InMemoryIdempotencyGuard,
    JsonFileIdempotencyGuard,
)
from lknpd.models.income import (
    CanceledIncome,
    IncomeClient,
    IncomeItem,
    IncomeList,
    IncomeListItem,
    IncomeSummary,
    NewIncome,
)
from lknpd.models.invoice import NewInvoice
from lknpd.models.payment import PaymentTypeItem, PaymentTypeTable
from lknpd.models.receipt import Receipt
from lknpd.models.tax import (
    IncomeThreshold,
    TaxBonus,
    TaxCharge,
    TaxDebts,
    TaxEns,
    TaxRecord,
    TaxRegion,
    YearIncome,
)
from lknpd.models.user import User
from lknpd.transport.storage import (
    InMemoryTokenStorage,
    JsonFileTokenStorage,
    SessionState,
    TokenStorage,
)

__version__ = "0.1.0"

# Список сгруппирован по назначению, а не по алфавиту: так публичный API
# читается как оглавление библиотеки.
__all__ = [  # noqa: RUF022
    # Клиент и конфигурация
    "ClientConfig",
    "LknpdClient",
    "__version__",
    # Перечисления
    "BuyerType",
    "CancelComment",
    "IncomeType",
    "PaymentType",
    "ReceiptType",
    "SortBy",
    # Исключения
    "LknpdAuthError",
    "LknpdDuplicateRiskError",
    "LknpdError",
    "LknpdForbiddenError",
    "LknpdNotFoundError",
    "LknpdRateLimitError",
    "LknpdResponseError",
    "LknpdServerError",
    "LknpdTransportError",
    "LknpdValidationError",
    # Хранилище сессии
    "InMemoryTokenStorage",
    "JsonFileTokenStorage",
    "SessionState",
    "TokenStorage",
    # Защита от дублей
    "IdempotencyGuard",
    "IdempotencyRecord",
    "InMemoryIdempotencyGuard",
    "JsonFileIdempotencyGuard",
    # Модели
    "CanceledIncome",
    "IncomeClient",
    "IncomeItem",
    "IncomeList",
    "IncomeListItem",
    "IncomeSummary",
    "IncomeThreshold",
    "NewIncome",
    "NewInvoice",
    "PaymentTypeItem",
    "PaymentTypeTable",
    "Receipt",
    "TaxBonus",
    "TaxCharge",
    "TaxDebts",
    "TaxEns",
    "TaxRecord",
    "TaxRegion",
    "User",
    "YearIncome",
]
