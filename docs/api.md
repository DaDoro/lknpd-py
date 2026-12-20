---
title: "Справочник API — методы LknpdClient, исключения и ClientConfig"
description: "Полный справочник методов lknpd-py: api.income, api.receipt, api.user, api.tax, api.taxpayer, api.invoice, api.payment_type, иерархия исключений и настройки клиента."
---

# Справочник API

Все методы ресурсов — корутины на экземпляре `LknpdClient`.

## `LknpdClient`

- `LknpdClient(inn, password, *, storage=..., guard=..., config=..., http_client=...)`
- `LknpdClient.from_refresh_token(refresh_token, *, storage=..., guard=..., config=..., http_client=...)`
- `await api.authenticate()` — принудительная проверка учётных данных и получение токенов.
- `api.logout()` — сброс текущей сессии.
- `await api.aclose()` — закрытие HTTP-клиента (автоматически при использовании `async with`).
- Свойства: `api.config`, `api.inn`, `api.refresh_token`.

## Ресурсы

### `api.income` — доходы

| Метод | Описание |
|---|---|
| `create(name, amount, *, quantity, operation_time, client, payment_type, ignore_max_total_income_restriction, idempotency_key)` | Чек на одну позицию |
| `create_multiple(items, ...)` | Чек на несколько позиций (`IncomeItem`) |
| `cancel(receipt_uuid, comment, *, operation_time, partner_code)` | Аннулирование чека |
| `list(*, from_, to, offset, limit, sort_by, buyer_type, receipt_type)` | Страница списка доходов |
| `iterate(*, from_, to, page_size, ...)` | Async-генератор со сквозной пагинацией |
| `summary(*, from_, to)` | Сводка за период |

### `api.receipt` — чеки

- `print_url(receipt_uuid) -> str` — ссылка для печати / передачи покупателю.
- `json(receipt_uuid) -> Receipt` — структурированные данные чека.
- `download_print(receipt_uuid) -> bytes` — бинарный PDF.

### `api.user` — профиль

- `get() -> User` — данные налогоплательщика (ФИО, ИНН и др.).

### `api.tax` и `api.taxpayer` — налоги

- `tax.get() -> TaxRecord` — текущая сумма к оплате, ближайший срок, регионы.
- `tax.payments(*, oktmo=None, only_paid=...)` — платежи по налогу.
- `tax.history(*, oktmo=None) -> list[TaxCharge]` — история начислений.
- `taxpayer.debts() -> TaxDebts` — задолженности.
- `taxpayer.bonus() -> TaxBonus` — остаток налогового вычета и лимита 2,4 млн ₽.

### `api.invoice` — счета на оплату

- `create(...)`
- `create_multiple(...)`

В API ФНС есть только выставление счёта — списка и аннулирования нет.

### `api.payment_type` — способы оплаты

- `table() -> PaymentTypeTable`
- `favorite() -> PaymentTypeItem | None` (реализовано поверх `table()` по флагу `favorite`)

## Исключения

Любой неуспешный ответ ФНС превращается в исключение — клиент никогда не
возвращает словарь с ошибкой вместо результата.

```python
from lknpd import LknpdValidationError

try:
    await api.income.create("Услуга", "100")
except LknpdValidationError as exc:
    print(exc.api_message)  # текст от ФНС
    print(exc.status_code)  # HTTP-статус (400)
    print(exc.request_id)   # идентификатор запроса
```

Иерархия от базового `LknpdError`:

| Исключение | Когда возникает |
|---|---|
| `LknpdAuthError` | Неверный ИНН/пароль, отозванный или просроченный токен (`401`) |
| `LknpdValidationError` | Ошибка в содержимом запроса (`400`, `422`) или конфликт ключа идемпотентности |
| `LknpdForbiddenError` | Доступ запрещён (`403`) |
| `LknpdNotFoundError` | Объект не найден (`404`) |
| `LknpdRateLimitError` | Слишком много запросов (`429`) |
| `LknpdServerError` | Ошибка на стороне ФНС (`5xx`) |
| `LknpdTransportError` | Сетевая ошибка или таймаут |
| `LknpdResponseError` | Ответ не разобрался в ожидаемую модель |
| `LknpdDuplicateRiskError` | Повторная отправка небезопасна, требуется ручная проверка кабинета |

## Конфигурация (`ClientConfig`)

```python
from lknpd import ClientConfig, LknpdClient

config = ClientConfig(
    connect_timeout=10.0,
    read_timeout=30.0,
    write_timeout=30.0,
    pool_timeout=10.0,
    max_retries=3,
    backoff_factor=0.5,
    backoff_max=10.0,
    token_expiry_leeway=60.0,
)

client = LknpdClient(inn=..., password=..., config=config)
```

Свой `httpx.AsyncClient` (например, с прокси или общим пулом соединений) можно
передать через `http_client=`. Его закрытие остаётся на вызывающем коде.

## Логирование

```python
import logging

logging.getLogger("lknpd").setLevel(logging.DEBUG)
```

Логгеры: `lknpd.auth`, `lknpd.http`, `lknpd.income`. Пароли и токены в логи не
попадают, `__repr__` объектов их маскирует.
