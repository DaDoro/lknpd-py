---
title: Защита от дублей чеков и хранение сессии — lknpd-py
description: Как избежать двойного чека при таймауте в API «Мой налог» с помощью JsonFileIdempotencyGuard, сохранять сессию через JsonFileTokenStorage и работать по refresh_token без пароля.
---

# Защита от дублей чеков и хранение сессии

## Хранение сессии (`JsonFileTokenStorage`)

По умолчанию токены живут в памяти процесса: каждый запуск логинится заново и
генерирует новый `device_id`, из-за чего ФНС видит новое устройство.

Для ботов, служб и cron подключайте файловое хранилище:

```python
from lknpd import JsonFileTokenStorage, LknpdClient

client = LknpdClient(
    inn="123456789012",
    password="...",
    storage=JsonFileTokenStorage("~/.lknpd/session.json"),
)
```

Сохраняются `device_id`, `refresh_token`, `access_token` и срок его действия.
Файл пишется атомарно с правами `0600`.

## Работа на сервере без пароля

`refresh_token` бессрочный. Получите его один раз локально и деплойте на сервер
только токен:

```python
# один раз, локально
async with LknpdClient(inn=inn, password=password) as api:
    await api.authenticate()
    save_somewhere(api.refresh_token)

# позже, на сервере
async with LknpdClient.from_refresh_token(token) as api:
    await api.income.create(...)
```

Токен отзывается при смене пароля или выходе из всех устройств; в этом случае
клиент поднимет `LknpdAuthError`.

## Защита от дублей чеков (`JsonFileIdempotencyGuard`)

`POST /income` не идемпотентен. При обрыве связи ответ теряется, но чек мог уже
зарегистрироваться — слепой повтор создаст второй чек на ту же сумму.

```python
from decimal import Decimal
from lknpd import JsonFileIdempotencyGuard, LknpdClient, LknpdDuplicateRiskError

client = LknpdClient(
    inn="123456789012",
    password="...",
    guard=JsonFileIdempotencyGuard("~/.lknpd/idempotency.json"),
)

async with client as api:
    try:
        income = await api.income.create(
            name="Оплата заказа №1001",
            amount=Decimal("1500.00"),
            idempotency_key="order-1001",
        )
    except LknpdDuplicateRiskError:
        # Автоповтор запрещён — требуется ручная проверка кабинета ФНС.
        ...
```

### Как работает журнал идемпотентности

| Ситуация | Поведение |
|---|---|
| Ключ уже завершён успешно | Возвращается сохранённый чек, запрос к ФНС не идёт |
| Ключ переиспользован с другим содержимым | Поднимается `LknpdValidationError` |
| Ответ `400/422` (чек не создан) | Ключ освобождается, можно повторить исправленный запрос |
| Таймаут или `5xx`, затем повтор | Клиент ищет чек в ФНС за ±5 минут по сумме и наименованию; нашёл — возвращает его, не нашёл — `LknpdDuplicateRiskError` |

Аннулированные чеки при поиске пропускаются: если предыдущий чек отменён, можно
безопасно создать новый.

## Повторы (retries)

`429`, `5xx` и сетевые таймауты повторяются с экспоненциальной задержкой и
джиттером. **Создание чека и счёта не повторяется никогда** независимо от
значения `max_retries`.
