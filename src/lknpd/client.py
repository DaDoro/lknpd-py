"""Клиент API «Мой налог» — точка входа библиотеки."""

from __future__ import annotations

from types import TracebackType

import httpx

from lknpd.config import ClientConfig
from lknpd.idempotency import IdempotencyGuard
from lknpd.resources.income import IncomeResource
from lknpd.resources.invoice import InvoiceResource
from lknpd.resources.payment_type import PaymentTypeResource
from lknpd.resources.receipt import ReceiptResource
from lknpd.resources.tax import TaxpayerResource, TaxResource
from lknpd.resources.user import UserResource
from lknpd.transport.auth import AuthManager
from lknpd.transport.http import Transport, build_http_client
from lknpd.transport.storage import TokenStorage

__all__ = ["LknpdClient"]


class LknpdClient:
    """Асинхронный клиент личного кабинета самозанятого.

    Предпочтительный способ использования — асинхронный контекстный менеджер,
    он гарантирует закрытие HTTP-соединений:

        >>> async with LknpdClient(inn="123456789012", password="...") as api:
        ...     user = await api.user.get()

    Авторизация выполняется лениво, при первом запросе к API.

    Attributes:
        income: Доходы и чеки.
        receipt: Печатные формы чеков.
        user: Профиль.
        tax: Налог к уплате, начисления, история платежей.
        taxpayer: Задолженность и налоговый вычет.
        invoice: Счета на оплату.
        payment_type: Сохранённые способы получения оплаты.
    """

    def __init__(
        self,
        *,
        inn: str | None = None,
        password: str | None = None,
        refresh_token: str | None = None,
        storage: TokenStorage | None = None,
        guard: IdempotencyGuard | None = None,
        config: ClientConfig | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """
        Args:
            inn: ИНН самозанятого (12 цифр).
            password: Пароль от личного кабинета ФНС (не от Госуслуг). При
                входе через ЕСИА пароль нужно задать на lkfl2.nalog.ru.
            refresh_token: Сохранённый refresh-токен — альтернатива паролю.
            storage: Хранилище сессии. По умолчанию — в памяти процесса;
                для служб и cron используйте
                :class:`~lknpd.transport.storage.JsonFileTokenStorage`.
            guard: Журнал защиты от дублей чеков. Нужен, чтобы передавать
                ``idempotency_key`` в :meth:`IncomeResource.create`.
            config: Настройки таймаутов и повторов.
            http_client: Внешний ``httpx.AsyncClient`` — для прокси или общего
                пула соединений. Его закрытие остаётся на вызывающем коде.

        Raises:
            ValueError: Не передан ни пароль, ни refresh-токен.
        """
        self._config = config or ClientConfig()

        owns_client = http_client is None
        # httpx.AsyncClient не открывает соединений при создании, поэтому
        # исключение из AuthManager ниже ничего не оставляет незакрытым.
        client = http_client or build_http_client(self._config)
        auth = AuthManager(
            client,
            inn=inn,
            password=password,
            refresh_token=refresh_token,
            storage=storage,
            config=self._config,
        )
        self._transport = Transport(client, auth, config=self._config, owns_client=owns_client)

        self.income = IncomeResource(self._transport, guard=guard)
        self.receipt = ReceiptResource(self._transport)
        self.user = UserResource(self._transport)
        self.tax = TaxResource(self._transport)
        self.taxpayer = TaxpayerResource(self._transport)
        self.invoice = InvoiceResource(self._transport)
        self.payment_type = PaymentTypeResource(self._transport)

    @classmethod
    def from_refresh_token(
        cls,
        refresh_token: str,
        *,
        storage: TokenStorage | None = None,
        guard: IdempotencyGuard | None = None,
        config: ClientConfig | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> LknpdClient:
        """Создаёт клиент по сохранённому refresh-токену, без пароля.

        Предпочтительный способ для серверов: пароль от кабинета ФНС нигде не
        хранится. Refresh-токен бессрочный, но отзывается при смене пароля.
        """
        return cls(
            refresh_token=refresh_token,
            storage=storage,
            guard=guard,
            config=config,
            http_client=http_client,
        )

    @property
    def config(self) -> ClientConfig:
        return self._config

    @property
    def inn(self) -> str | None:
        """ИНН из профиля. Заполняется после первой успешной авторизации."""
        return self._transport.auth.inn

    @property
    def refresh_token(self) -> str | None:
        """Текущий refresh-токен — сохраните его, чтобы не хранить пароль."""
        return self._transport.auth.refresh_token

    async def authenticate(self) -> None:
        """Выполняет авторизацию явно, не дожидаясь первого запроса.

        Полезно, чтобы проверить учётные данные при старте приложения.
        """
        await self._transport.auth.get_access_token()

    def logout(self) -> None:
        """Забывает токены и очищает сохранённое состояние сессии."""
        self._transport.auth.logout()

    async def aclose(self) -> None:
        """Закрывает HTTP-соединения.

        Внешний ``http_client`` не закрывается — им управляет вызывающий код.
        """
        await self._transport.aclose()

    async def __aenter__(self) -> LknpdClient:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    def __repr__(self) -> str:
        """Никогда не раскрывает пароль и токены."""
        return f"LknpdClient(inn={self.inn!r})"
