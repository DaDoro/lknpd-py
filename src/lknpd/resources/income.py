"""Доходы: регистрация, аннулирование, список, сводка."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from lknpd.enums import BuyerType, CancelComment, PaymentType, ReceiptType, SortBy
from lknpd.exceptions import LknpdDuplicateRiskError, LknpdValidationError
from lknpd.idempotency import IdempotencyGuard
from lknpd.models.income import (
    CanceledIncome,
    CancelIncomeRequest,
    IncomeClient,
    IncomeItem,
    IncomeList,
    IncomeListItem,
    IncomeRequest,
    IncomeSummary,
    NewIncome,
    ServiceItem,
)
from lknpd.resources.base import BaseResource
from lknpd.utils.dt import now_local, to_api_datetime
from lknpd.utils.money import MoneyLike, calc_total

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence

__all__ = ["IncomeResource"]

logger = logging.getLogger("lknpd.income")

#: Окно поиска потерянного чека вокруг времени незавершённой попытки.
_RECOVERY_WINDOW = timedelta(minutes=5)

#: Сколько чеков просматривать при восстановлении. Больше окна не нужно —
#: за 10 минут самозанятый физически не выставит сотню чеков.
_RECOVERY_LIMIT = 100

#: Границы суток, подставляемые к «голой» дате в фильтрах периода.
_DAY_START = time(0, 0, 0)
_DAY_END = time(23, 59, 59)


class IncomeResource(BaseResource):
    """Раздел «Доходы» личного кабинета."""

    def __init__(self, transport: Any, *, guard: IdempotencyGuard | None = None) -> None:
        super().__init__(transport)
        self._guard = guard

    async def create(
        self,
        name: str,
        amount: MoneyLike,
        *,
        quantity: MoneyLike = 1,
        operation_time: datetime | date | None = None,
        client: IncomeClient | None = None,
        payment_type: PaymentType = PaymentType.CASH,
        ignore_max_total_income_restriction: bool = False,
        idempotency_key: str | None = None,
    ) -> NewIncome:
        """Регистрирует доход из одной позиции.

        Args:
            name: Наименование услуги.
            amount: Цена за единицу. ``Decimal``, ``int`` или строка —
                ``float`` отвергается, см. :mod:`lknpd.utils.money`.
            quantity: Количество.
            operation_time: Время расчёта. По умолчанию — текущий момент.
                ``date`` дополняется полднем.
            client: Сведения о покупателе. По умолчанию — физлицо.
            payment_type: Способ расчёта.
            ignore_max_total_income_restriction: Игнорировать проверку лимита
                годового дохода (2,4 млн ₽).
            idempotency_key: Ключ защиты от дублей. Требует ``guard`` в клиенте.

        Returns:
            :class:`~lknpd.models.income.NewIncome` с UUID чека.
        """
        return await self.create_multiple(
            [IncomeItem(name=name, amount=amount, quantity=quantity)],
            operation_time=operation_time,
            client=client,
            payment_type=payment_type,
            ignore_max_total_income_restriction=ignore_max_total_income_restriction,
            idempotency_key=idempotency_key,
        )

    async def create_multiple(
        self,
        items: Sequence[IncomeItem],
        *,
        operation_time: datetime | date | None = None,
        client: IncomeClient | None = None,
        payment_type: PaymentType = PaymentType.CASH,
        ignore_max_total_income_restriction: bool = False,
        idempotency_key: str | None = None,
    ) -> NewIncome:
        """Регистрирует доход из нескольких позиций.

        ``totalAmount`` считается как сумма округлённых стоимостей позиций —
        так значение всегда сходится со строками чека.
        """
        if not items:
            raise ValueError("Список позиций пуст — чек создать нельзя")

        payload = self._build_income_payload(
            items,
            operation_time=operation_time,
            client=client,
            payment_type=payment_type,
            ignore_max_total_income_restriction=ignore_max_total_income_restriction,
        )

        if idempotency_key is None:
            return await self._post_income(payload)

        if self._guard is None:
            raise ValueError(
                "Передан idempotency_key, но защита от дублей не настроена. "
                "Создайте клиент с параметром guard=..., например "
                "LknpdClient(..., guard=JsonFileIdempotencyGuard('~/.lknpd/idempotency.json'))"
            )
        return await self._create_guarded(payload, items, idempotency_key)

    def _build_income_payload(
        self,
        items: Sequence[IncomeItem],
        *,
        operation_time: datetime | date | None,
        client: IncomeClient | None,
        payment_type: PaymentType,
        ignore_max_total_income_restriction: bool,
    ) -> dict[str, Any]:
        services = [ServiceItem(name=i.name, amount=i.amount, quantity=i.quantity) for i in items]
        request = IncomeRequest(
            payment_type=payment_type,
            ignore_max_total_income_restriction=ignore_max_total_income_restriction,
            client=client or IncomeClient.individual(),
            request_time=now_local(),
            operation_time=to_api_datetime(operation_time),
            services=services,
            total_amount=calc_total(item.total for item in items),
        )
        return request.to_payload()

    async def _post_income(self, payload: dict[str, Any]) -> NewIncome:
        # retryable=False принципиально: повтор по таймауту создал бы второй чек.
        data = await self._transport.post_json(
            "/income", json=payload, context="создание чека", retryable=False
        )
        return self._parse(NewIncome, data, context="создание чека")

    async def _create_guarded(
        self,
        payload: dict[str, Any],
        items: Sequence[IncomeItem],
        key: str,
    ) -> NewIncome:
        assert self._guard is not None
        fingerprint = _fingerprint(payload)
        record = self._guard.get(key)

        if record is not None and record.status == "done" and record.receipt_uuid:
            if record.fingerprint and record.fingerprint != fingerprint:
                raise LknpdValidationError(
                    f"Ключ идемпотентности {key!r} уже использован для другого чека. "
                    "Повторное использование ключа с изменённым содержимым запрещено."
                )
            logger.info("чек по ключу %s уже зарегистрирован: %s", key, record.receipt_uuid)
            return NewIncome(approved_receipt_uuid=record.receipt_uuid)

        if record is not None and record.status == "pending":
            logger.warning("найдена незавершённая попытка по ключу %s, ищем чек в ФНС", key)
            recovered = await self._recover_pending(record.created_at, items)
            if recovered is not None:
                self._guard.complete(key, recovered)
                return NewIncome(approved_receipt_uuid=recovered)
            raise LknpdDuplicateRiskError(
                f"Предыдущая отправка по ключу {key!r} прервалась, и найти соответствующий "
                "чек в ФНС не удалось. Повтор может создать дубль — проверьте кабинет "
                "вручную. После проверки удалите запись из журнала (guard.discard(key)) "
                "или отметьте её как выполненную (guard.complete(key, uuid))."
            )

        self._guard.begin(key, fingerprint)
        try:
            income = await self._post_income(payload)
        except LknpdValidationError:
            # 400/422 — ФНС отвергла запрос по содержанию, чек не создан.
            # Запись снимаем, чтобы исправленный запрос прошёл по тому же ключу.
            self._guard.discard(key)
            raise
        # Прочие ошибки (таймаут, 5xx) оставляют запись `pending`: исход
        # неизвестен, и следующая попытка пойдёт через восстановление.

        self._guard.complete(key, income.approved_receipt_uuid)
        return income

    async def _recover_pending(
        self,
        started_at: datetime,
        items: Sequence[IncomeItem],
    ) -> str | None:
        """Ищет чек, который мог быть создан прерванной попыткой.

        Сопоставление идёт по времени, сумме и наименованию первой позиции.
        Аннулированные чеки пропускаются: если предыдущий чек уже отменён,
        корректно создать новый.
        """
        expected_total = calc_total(item.total for item in items)
        expected_name = items[0].name

        try:
            page = await self.list(
                from_=started_at - _RECOVERY_WINDOW,
                to=started_at + _RECOVERY_WINDOW,
                limit=_RECOVERY_LIMIT,
                sort_by=SortBy.OPERATION_TIME_DESC,
            )
        except Exception as exc:
            logger.warning("не удалось запросить список доходов для восстановления: %s", exc)
            return None

        for entry in page.content:
            if entry.is_cancelled or not entry.approved_receipt_uuid:
                continue
            if entry.total_amount is None or entry.total_amount != expected_total:
                continue
            if not _matches_name(entry, expected_name):
                continue
            logger.info("найден чек прерванной попытки: %s", entry.approved_receipt_uuid)
            return entry.approved_receipt_uuid
        return None

    async def cancel(
        self,
        receipt_uuid: str,
        comment: CancelComment = CancelComment.MISTAKE,
        *,
        operation_time: datetime | date | None = None,
        partner_code: str | None = None,
    ) -> CanceledIncome:
        """Аннулирует чек.

        Args:
            receipt_uuid: UUID чека (``approved_receipt_uuid``).
            comment: Причина: ошибка при формировании или возврат средств.
            operation_time: Время операции аннулирования. По умолчанию — сейчас.
            partner_code: Код партнёра, если чек создавался через партнёра.
        """
        moment = to_api_datetime(operation_time)
        request = CancelIncomeRequest(
            receipt_uuid=receipt_uuid,
            comment=comment.value,
            operation_time=moment,
            request_time=moment,
            partner_code=partner_code,
        )
        data = await self._transport.post_json(
            "/cancel", json=request.to_payload(), context="аннулирование чека", retryable=False
        )
        # Полезная нагрузка лежит во вложенном `incomeInfo`.
        payload = data.get("incomeInfo") if isinstance(data, dict) else None
        return self._parse(CanceledIncome, payload or data, context="аннулирование чека")

    async def list(
        self,
        *,
        from_: datetime | date | None = None,
        to: datetime | date | None = None,
        offset: int = 0,
        limit: int = 20,
        sort_by: SortBy = SortBy.OPERATION_TIME_DESC,
        buyer_type: BuyerType | None = None,
        receipt_type: ReceiptType | None = None,
    ) -> IncomeList:
        """Возвращает страницу списка доходов.

        Args:
            from_: Начало периода. ``date`` берётся с начала суток.
            to: Конец периода. ``date`` берётся по конец суток.
            offset: Смещение от начала выборки.
            limit: Размер страницы.
            sort_by: Порядок сортировки.
            buyer_type: Фильтр по типу покупателя.
            receipt_type: Фильтр по состоянию чека.
        """
        params: dict[str, Any] = {
            "offset": offset,
            "limit": limit,
            "sortBy": sort_by.value,
        }
        if from_ is not None:
            params["from"] = to_api_datetime(from_, default_time=_DAY_START).isoformat()
        if to is not None:
            params["to"] = to_api_datetime(to, default_time=_DAY_END).isoformat()
        if buyer_type is not None:
            params["buyerType"] = buyer_type.value
        if receipt_type is not None:
            params["receiptType"] = receipt_type.value

        data = await self._transport.get_json("/incomes", params=params, context="список доходов")
        return self._parse(IncomeList, data, context="список доходов")

    async def iterate(
        self,
        *,
        from_: datetime | date | None = None,
        to: datetime | date | None = None,
        page_size: int = 50,
        sort_by: SortBy = SortBy.OPERATION_TIME_DESC,
        buyer_type: BuyerType | None = None,
        receipt_type: ReceiptType | None = None,
    ) -> AsyncIterator[IncomeListItem]:
        """Перебирает все доходы за период, сам запрашивая следующие страницы.

        Yields:
            Элементы списка доходов по одному.
        """
        offset = 0
        while True:
            page = await self.list(
                from_=from_,
                to=to,
                offset=offset,
                limit=page_size,
                sort_by=sort_by,
                buyer_type=buyer_type,
                receipt_type=receipt_type,
            )
            if not page.content:
                return

            for item in page.content:
                yield item

            # Неполная страница — данные закончились. Проверка размера надёжнее
            # флага `hasMore`, который ФНС возвращает не во всех ответах.
            if len(page.content) < page_size:
                return
            offset += len(page.content)

    async def summary(
        self,
        *,
        from_: datetime | date | None = None,
        to: datetime | date | None = None,
    ) -> IncomeSummary:
        """Возвращает сводку по доходам за период — ``GET /incomes/summary``."""
        params: dict[str, Any] = {}
        if from_ is not None:
            params["from"] = to_api_datetime(from_, default_time=_DAY_START).isoformat()
        if to is not None:
            params["to"] = to_api_datetime(to, default_time=_DAY_END).isoformat()

        data = await self._transport.get_json(
            "/incomes/summary", params=params, context="сводка по доходам"
        )
        return self._parse(IncomeSummary, data, context="сводка по доходам")


def _fingerprint(payload: dict[str, Any]) -> str:
    """Отпечаток тела запроса без изменчивых полей.

    ``requestTime`` исключается: он меняется при каждом вызове, и с ним
    повторная отправка того же чека выглядела бы как другой запрос.
    """
    stable = {key: value for key, value in payload.items() if key != "requestTime"}
    encoded = json.dumps(stable, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _matches_name(entry: IncomeListItem, expected_name: str) -> bool:
    """Проверяет, что чек содержит ожидаемое наименование позиции."""
    if entry.name == expected_name:
        return True
    return any(service.name == expected_name for service in entry.services)
