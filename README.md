# lknpd-py

![lknpd-py — асинхронный Python-клиент API ФНС «Мой налог»](https://raw.githubusercontent.com/DaDoro/lknpd-py/main/docs/assets/social-preview.png)

[![PyPI](https://img.shields.io/pypi/v/lknpd-py)](https://pypi.org/project/lknpd-py/)
[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-indigo.svg)](https://dadoro.github.io/lknpd-py/)
[![Python](https://img.shields.io/pypi/pyversions/lknpd-py)](https://pypi.org/project/lknpd-py/)
[![CI](https://github.com/DaDoro/lknpd-py/actions/workflows/ci.yml/badge.svg)](https://github.com/DaDoro/lknpd-py/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/DaDoro/lknpd-py/blob/main/LICENSE)
[![mypy strict](https://img.shields.io/badge/mypy-strict-blue.svg)](https://github.com/DaDoro/lknpd-py)

Асинхронный Python-клиент неофициального **API ФНС «Мой налог»** ([lknpd.nalog.ru](https://lknpd.nalog.ru))
для автоматизации чеков самозанятых (НПД): регистрация доходов, аннулирование чеков,
проверка налогов и лимита, выставление счетов на оплату. Подходит для Telegram-ботов,
интернет-магазинов, CRM и фоновых скриптов.

> **Дисклеймер.** Библиотека неофициальная. API ФНС публично не документирован и
> может измениться без предупреждения. Вы отвечаете за корректность отправляемой
> в налоговую отчётности.

**Требования:** Python 3.11+ · `httpx` · `pydantic` v2

---

## Установка

```bash
pip install lknpd-py
```

Для закрепления минорной версии в `requirements.txt` или `pyproject.toml`:

```text
lknpd-py>=0.1.1,<0.2
```

Установка конкретной версии из GitHub:

```bash
pip install "lknpd-py @ git+https://github.com/DaDoro/lknpd-py@v0.1.1"
```

Для разработки самой библиотеки:

```bash
git clone https://github.com/DaDoro/lknpd-py.git
cd lknpd-py
pip install -e ".[dev]"
```

## Почему lknpd-py

- **Только `Decimal`, без `float`.** Суммы не теряют копейки при сериализации, итог считается по уже округлённым позициям.
- **Защита от дублей чеков.** `JsonFileIdempotencyGuard` не даёт задвоить доход при таймауте или `5xx` — при повторе клиент сначала ищет уже созданный чек в ФНС.
- **Персистентная сессия и работа без пароля.** Токены и `device_id` сохраняются атомарно с правами `0600`, поддерживается запуск по бессрочному `refresh_token`.
- **Строгая типизация и модели Pydantic v2.** `mypy --strict`, `py.typed`, `extra="allow"` (новые поля API не роняют разбор).
- **Сверено с живым API ФНС.** Без несуществующих эндпоинтов и с правильными HTTP-методами (`POST /taxes/history`, `POST /taxes/payments` и др.).

## Быстрый старт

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

`password` — пароль от личного кабинета ФНС, **не** от Госуслуг. Если вы входите
через ЕСИА, пароль нужно предварительно задать на
[lkfl2.nalog.ru](https://lkfl2.nalog.ru).

---

## Ключевые решения

### Деньги — только `Decimal`, `float` отвергается

```python
await api.income.create("Услуга", 1500.50)          # TypeError
await api.income.create("Услуга", Decimal("1500.50"))  # OK
await api.income.create("Услуга", "1500.50")           # OK
await api.income.create("Услуга", 1500)                # OK
```

`Decimal(0.1)` — это `0.1000000000000000055511151231257827…`. Такие суммы уходят в
налоговую и расходятся с ожидаемыми копейками, поэтому `float` не принимается на
входе вообще. `totalAmount` считается как сумма **уже округлённых** позиций, что
гарантирует совпадение итога со строками чека — иначе ФНС отклоняет документ.

### Время операции сохраняется как есть

```python
await api.income.create("Услуга", "100", operation_time=datetime(2026, 8, 15, 9, 15, tzinfo=MSK))
# operationTime = "2026-08-15T09:15:00+03:00"
```

Голая `date` дополняется полднем (а не концом суток — полдень не перескакивает в
соседние сутки при пересчёте часовых поясов):

```python
await api.income.create("Услуга", "100", operation_time=date(2026, 8, 15))
# operationTime = "2026-08-15T12:00:00+03:00"
```

### Ошибка API — всегда исключение

Клиент никогда не возвращает словарь с ошибкой вместо результата:

```python
from lknpd import LknpdValidationError

try:
    await api.income.create("Услуга", "100")
except LknpdValidationError as exc:
    print(exc.api_message)   # «Превышен лимит дохода» — текст от ФНС
    print(exc.status_code)   # 400
    print(exc.request_id)    # для обращения в поддержку
```

Иерархия: `LknpdError` → `LknpdAuthError`, `LknpdValidationError`,
`LknpdForbiddenError`, `LknpdNotFoundError`, `LknpdRateLimitError`,
`LknpdServerError`, `LknpdTransportError`, `LknpdResponseError`,
`LknpdDuplicateRiskError`.

### Повторы

`429`, `5xx` и сетевые таймауты повторяются с экспоненциальной задержкой и
джиттером. **Создание чека и счёта не повторяется никогда** — повтор по таймауту
создал бы второй чек на ту же услугу.

---

## Хранение сессии

По умолчанию токены живут в памяти процесса: каждый запуск логинится заново и
генерирует новый `device_id`, из-за чего ФНС видит новое устройство.

Для служб и cron используйте файловое хранилище:

```python
from lknpd import JsonFileTokenStorage, LknpdClient

client = LknpdClient(
    inn="123456789012",
    password="...",
    storage=JsonFileTokenStorage("~/.lknpd/session.json"),
)
```

Сохраняются `device_id`, `refresh_token`, `access_token` и срок его действия.
Файл создаётся с правами `0600`, запись атомарная.

### Работа без пароля

`refresh_token` бессрочный. Получив его один раз, пароль на сервере можно не
хранить:

```python
async with LknpdClient(inn=inn, password=password) as api:
    await api.authenticate()
    save_somewhere(api.refresh_token)

# позже, на сервере
async with LknpdClient.from_refresh_token(token) as api:
    await api.income.create(...)
```

Токен отзывается при смене пароля или выходе из всех устройств; в этом случае
клиент поднимет `LknpdAuthError`.

---

## Защита от дублей чеков

`POST /income` не идемпотентен. Опасен обрыв связи: ответ потерян, но чек мог
быть зарегистрирован — слепой повтор задваивает доход.

```python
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
            idempotency_key="order-1001",   # идентификатор из вашей системы
        )
    except LknpdDuplicateRiskError:
        # Требуется ручная проверка кабинета — автоповтор запрещён.
        ...
```

Как это работает:

| Ситуация | Поведение |
|---|---|
| Ключ уже завершён успешно | Возвращается сохранённый чек, запрос к ФНС не идёт |
| Ключ переиспользован с другим содержимым | `LknpdValidationError` |
| Ответ `400/422` (чек не создан) | Ключ освобождается, можно повторить исправленный запрос |
| Таймаут или `5xx`, затем повтор | Клиент ищет чек в ФНС за ±5 минут по сумме и наименованию; нашёл — возвращает его, не нашёл — `LknpdDuplicateRiskError` |

Аннулированные чеки при поиске пропускаются: если предыдущий чек уже отменён,
корректно создать новый.

---

## Справочник API

Все методы — корутины на экземпляре `LknpdClient`.

### `api.income` — доходы

| Метод | Описание |
|---|---|
| `create(name, amount, *, quantity, operation_time, client, payment_type, ignore_max_total_income_restriction, idempotency_key)` | Чек на одну позицию |
| `create_multiple(items, ...)` | Чек на несколько позиций (`IncomeItem`) |
| `cancel(receipt_uuid, comment, *, operation_time, partner_code)` | Аннулирование |
| `list(*, from_, to, offset, limit, sort_by, buyer_type, receipt_type)` | Страница списка |
| `iterate(*, from_, to, page_size, ...)` | Async-генератор со сквозной пагинацией |
| `summary(*, from_, to)` | Сводка за период |

### `api.receipt` — чеки

`print_url(uuid)` · `json(uuid)` · `download_print(uuid) -> bytes`

### `api.user` — профиль

`get() -> User`

### `api.tax` / `api.taxpayer` — налоги

`tax.get()` · `tax.payments(*, oktmo, only_paid)` · `tax.history(*, oktmo)` ·
`taxpayer.debts()` · `taxpayer.bonus()`

```python
tax = await api.tax.get()
tax.total_for_payment          # Decimal("1234.56") — к оплате
tax.due_date                   # ближайший срок среди регионов
tax.regions[0].name            # регион постановки на учёт

bonus = await api.taxpayer.bonus()
bonus.bonus_amount             # остаток налогового вычета
bonus.remaining_limit          # сколько ещё можно заработать до 2,4 млн ₽
bonus.income_for_year(2026)    # разбивка по году (ключи — годы строкой)

for charge in await api.tax.history():
    charge.tax_amount, charge.unpaid_amount, charge.is_paid, charge.due_date
```

### `api.invoice` — счета на оплату

`create(...)` · `create_multiple(...)` — только выставление; списка и
аннулирования в API нет.

### `api.payment_type` — способы оплаты

`table()` · `favorite()`

### Покупатели

```python
from lknpd import IncomeClient

IncomeClient.individual()                                      # физлицо (по умолчанию)
IncomeClient.legal_entity(name="ООО Ромашка", inn="7707083893")  # юрлицо или ИП
IncomeClient.foreign_agency(name="Acme Inc.")                    # иностранная организация
```

### Несколько позиций

```python
from lknpd import IncomeItem

await api.income.create_multiple([
    IncomeItem("Разработка макета", Decimal("15000.00")),
    IncomeItem("Правки", Decimal("2500.00"), quantity=3),
])
```

---

## Настройка

```python
from lknpd import ClientConfig, LknpdClient

config = ClientConfig(
    connect_timeout=10.0,
    read_timeout=30.0,
    max_retries=3,
    backoff_factor=0.5,
    token_expiry_leeway=60.0,   # за сколько секунд до истечения обновлять токен
)

client = LknpdClient(inn=..., password=..., config=config)
```

Свой HTTP-клиент (прокси, общий пул) — через `http_client=`; его закрытие
остаётся на вызывающем коде.

### Логирование

```python
import logging
logging.getLogger("lknpd").setLevel(logging.DEBUG)
```

Логгеры: `lknpd.auth`, `lknpd.http`, `lknpd.income`. Пароли и токены в логи не
попадают, `__repr__` объектов их маскирует.

---

## Документация

Полная документация: **[dadoro.github.io/lknpd-py](https://dadoro.github.io/lknpd-py/)**
(быстрый старт, защита от дублей, внедрение в бота/магазин/CRM, справочник API,
эндпоинты `lknpd.nalog.ru`, FAQ).

## Внедрение в проект

Если подключаете библиотеку к боту, магазину или CRM, где уже ходят деньги —
[docs/INTEGRATION.md](https://github.com/DaDoro/lknpd-py/blob/main/docs/INTEGRATION.md):
порядок шагов, ловушки и чеклист перед деплоем.

## Примеры

| Файл | Что показывает |
|---|---|
| [examples/quickstart.py](https://github.com/DaDoro/lknpd-py/blob/main/examples/quickstart.py) | Минимальный сценарий: чек и ссылка на него |
| [examples/automation.py](https://github.com/DaDoro/lknpd-py/blob/main/examples/automation.py) | Несопровождаемый запуск: файловая сессия + защита от дублей |
| [examples/smoke.py](https://github.com/DaDoro/lknpd-py/blob/main/examples/smoke.py) | Проверка против живого API ФНС |

---

## Разработка

```bash
python -m pytest -q            # 157 тестов, без обращений к сети
python -m mypy                 # strict
python -m ruff check src tests
python -m ruff format src tests
```

Сетевые вызовы в тестах замоканы через `respx` — тестовый прогон не обращается к
ФНС и не создаёт чеков.

### Статус покрытия эндпоинтов

Сверено с живым API 15.08.2026 — путь и состав полей модели.

| Эндпоинт | Путь | Модель ответа |
|---|---|---|
| `POST /auth/lkfl`, `POST /auth/token` | ✅ | ✅ |
| `GET /user` | ✅ | ✅ |
| `GET /incomes` | ✅ | ✅ |
| `GET /incomes/summary` | ✅ | ✅ |
| `GET /taxes` | ✅ | ✅ |
| `GET /taxpayer/debts` | ✅ | ✅ |
| `GET /taxpayer/bonus` | ✅ | ✅ |
| `POST /taxes/history` | ✅ POST, не GET | ✅ |
| `POST /taxes/payments` | ✅ POST, не GET | ⚠️ на аккаунте проверки список был пуст |
| `GET /payment-type/table` | ✅ | ⚠️ на аккаунте проверки список был пуст |
| `POST /income` | ✅ | ✅ |
| `POST /cancel` | ✅ | ✅ |
| `GET /receipt/{inn}/{uuid}/json` | ✅ | ✅ `description` — массив, не строка |
| `GET /receipt/{inn}/{uuid}/print` | ✅ | — бинарный PDF |

Чего в API **нет**, вопреки сторонним клиентам:

- `GET /payment-type/favorite` → 404. `api.payment_type.favorite()` реализован
  поверх `table()` по флагу `favorite`.
- `GET /invoice` → 405. Списка счетов, получения по идентификатору и
  аннулирования нет — у `api.invoice` только `create()` и `create_multiple()`.

Все модели помечены `extra="allow"`: неизвестные поля не роняют разбор и
сохраняются в `model_extra`, так что при расхождении данные не теряются.

Перепроверить в любой момент: `python examples/smoke.py` (только чтение, в
налоговой ничего не создаёт).

## Частые вопросы (FAQ)

### Есть ли у «Мой налог» официальное API?

Нет. Открытого REST API для самостоятельной интеграции у ФНС нет — `lknpd-py`
работает через внутренний (неофициальный) API веб-кабинета
[lknpd.nalog.ru](https://lknpd.nalog.ru).

### Почему не подходит пароль от Госуслуг?

`POST /auth/lkfl` принимает пароль от личного кабинета налогоплательщика ФНС, а
не пароль ЕСИА. Если вы обычно входите через Госуслуги, задайте отдельный пароль
в настройках на [lkfl2.nalog.ru](https://lkfl2.nalog.ru).

### Можно ли не хранить пароль на сервере?

Да. Один раз получите `refresh_token` через `api.authenticate()` и запускайте
клиент через `LknpdClient.from_refresh_token(token)`. Токен отзывается только
при смене пароля или выходе со всех устройств.

### Что делать при таймауте во время создания чека?

Передавайте `idempotency_key` (например, ID заказа в вашей системе) и подключите
`JsonFileIdempotencyGuard`. При повторном вызове клиент проверит, не успел ли
чек создаться в ФНС за ±5 минут: если нашёл — вернёт его, если нет — поднимет
`LknpdDuplicateRiskError` вместо создания дубля.

## Лицензия

MIT
