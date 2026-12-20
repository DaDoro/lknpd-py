---
title: Быстрый старт — как выбить чек самозанятого на Python через lknpd-py
description: Пошаговые примеры создания чека, аннулирования, работы с юрлицами и иностранными компаниями, нескольких позиций и проверки налогов через API «Мой налог».
---

# Быстрый старт

## Авторизация

`password` — пароль от личного кабинета ФНС, **не** от Госуслуг. Если вы входите
через ЕСИА, задайте пароль заранее в настройках на [lkfl2.nalog.ru](https://lkfl2.nalog.ru).

!!! warning "Боевой контур"
    Тестовой среды у ФНС нет: `api.income.create()` создаёт настоящий налоговый
    документ. Тестовый чек всегда аннулируйте через `api.income.cancel(...)`.

## Создание чека и ссылка на него

```python
import asyncio
from decimal import Decimal

from lknpd import CancelComment, LknpdClient


async def main() -> None:
    async with LknpdClient(inn="123456789012", password="...") as api:
        user = await api.user.get()
        print(f"Вход выполнен: {user.display_name} (ИНН {user.inn})")

        income = await api.income.create(
            name="Консультационные услуги",
            amount=Decimal("100.00"),
            quantity=1,
        )
        print("UUID:", income.approved_receipt_uuid)
        print("Ссылка:", await api.receipt.print_url(income.approved_receipt_uuid))

        # Аннулирование тестового чека
        await api.income.cancel(income.approved_receipt_uuid, CancelComment.MISTAKE)


asyncio.run(main())
```

## Деньги — только `Decimal`

```python
await api.income.create("Услуга", 1500.50)              # TypeError
await api.income.create("Услуга", Decimal("1500.50"))   # OK
await api.income.create("Услуга", "1500.50")            # OK
await api.income.create("Услуга", 1500)                 # OK
```

`Decimal(0.1)` даёт `0.10000000000000000555…` — такие значения расходятся с
ожидаемыми копейками, поэтому `float` отвергается на входе. `totalAmount`
считается как сумма уже округлённых позиций.

## Время операции

```python
from datetime import date, datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))

await api.income.create("Услуга", "100", operation_time=datetime(2026, 8, 15, 9, 15, tzinfo=MSK))
# operationTime = "2026-08-15T09:15:00+03:00"

await api.income.create("Услуга", "100", operation_time=date(2026, 8, 15))
# operationTime = "2026-08-15T12:00:00+03:00"
```

Голая `date` дополняется полднем, чтобы при пересчёте часовых поясов дата не
сдвигалась на соседние сутки.

## Покупатели: физлицо, юрлицо, иностранец

```python
from lknpd import IncomeClient

IncomeClient.individual()                                          # физлицо (по умолчанию)
IncomeClient.legal_entity(name="ООО Ромашка", inn="7707083893")    # юрлицо или ИП
IncomeClient.foreign_agency(name="Acme Inc.")                      # иностранная организация
```

## Несколько позиций в одном чеке

```python
from decimal import Decimal
from lknpd import IncomeItem

await api.income.create_multiple([
    IncomeItem("Разработка макета", Decimal("15000.00")),
    IncomeItem("Правки", Decimal("2500.00"), quantity=3),
])
```

## Проверка налогов и остатка лимита

```python
tax = await api.tax.get()
print(tax.total_for_payment)        # Decimal — сумма к оплате
print(tax.due_date)                 # ближайший срок оплаты

bonus = await api.taxpayer.bonus()
print(bonus.bonus_amount)           # остаток налогового вычета
print(bonus.remaining_limit)        # сколько осталось до лимита 2,4 млн ₽
print(bonus.income_for_year(2026))  # разбивка дохода по году

for charge in await api.tax.history():
    print(charge.tax_amount, charge.unpaid_amount, charge.is_paid, charge.due_date)
```

Полные запускаемые скрипты лежат в [examples/](https://github.com/DaDoro/lknpd-py/tree/main/examples) на GitHub.
