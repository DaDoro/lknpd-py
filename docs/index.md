---
title: "lknpd-py — асинхронный Python-клиент API ФНС «Мой налог» (lknpd.nalog.ru)"
description: "Асинхронная библиотека на Python для работы с API ФНС «Мой налог» (lknpd.nalog.ru): автоматизация чеков самозанятых, защита от дублей, строгий Decimal, Pydantic v2 и httpx."
---

# lknpd-py

Асинхронный Python-клиент неофициального **API ФНС «Мой налог»** ([lknpd.nalog.ru](https://lknpd.nalog.ru))
для автоматизации чеков самозанятых (НПД): регистрация доходов, аннулирование чеков,
проверка налогов и лимита, выставление счетов на оплату. Подходит для Telegram-ботов,
интернет-магазинов, CRM и фоновых скриптов.

> **Дисклеймер.** Библиотека неофициальная. API ФНС публично не документирован и
> может измениться без предупреждения. Вы отвечаете за корректность отправляемой
> в налоговую отчётности.

**Требования:** Python 3.11+ · `httpx` · `pydantic` v2 · лицензия MIT

## Установка из PyPI

```bash
pip install lknpd-py
```

Для закрепления минорной версии в `requirements.txt` или `pyproject.toml`:

```text
lknpd-py>=0.1.1,<0.2
```

## Минимальный пример

```python
import asyncio
from decimal import Decimal

from lknpd import LknpdClient


async def main() -> None:
    async with LknpdClient(inn="123456789012", password="...") as api:
        income = await api.income.create(
            name="Консультационные услуги",
            amount=Decimal("1500.00"),
        )
        print(income.approved_receipt_uuid)
        print(await api.receipt.print_url(income.approved_receipt_uuid))


asyncio.run(main())
```

## Почему lknpd-py

- **Только `Decimal`, без `float`.** Суммы не теряют копейки при сериализации, итог считается по уже округлённым позициям.
- **Защита от дублей чеков.** `JsonFileIdempotencyGuard` предотвращает двойную фискализацию при таймаутах и ошибках `5xx`.
- **Персистентная сессия и работа без пароля.** Токены и `device_id` пишутся атомарно с правами `0600`; на сервере достаточно `refresh_token`.
- **Строгая типизация и Pydantic v2.** `mypy --strict`, `py.typed`, `extra="allow"` — новые поля в ответах ФНС не ломают разбор.
- **Сверено с живым API.** Реальные HTTP-методы (`POST /taxes/history`, `POST /taxes/payments`) и никаких вымышленных эндпоинтов.

## Куда идти дальше

| Раздел | О чём |
|---|---|
| [Быстрый старт](quickstart.md) | Создание и аннулирование чека, покупатели, несколько позиций, налоги |
| [Защита от дублей и сессия](idempotency.md) | `JsonFileIdempotencyGuard`, `JsonFileTokenStorage`, работа по `refresh_token` |
| [Внедрение в проект](INTEGRATION.md) | Подключение к Telegram-боту, магазину или CRM + чеклист перед деплоем |
| [Справочник API](api.md) | Все методы клиента, исключения, `ClientConfig`, логирование |
| [Эндпоинты lknpd.nalog.ru](endpoints.md) | Таблица сверки с живым API ФНС и известные расхождения |
| [FAQ](faq.md) | Частые вопросы про пароль ФНС, дубли чеков и официальное API |
