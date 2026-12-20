---
title: "Эндпоинты API ФНС «Мой налог» (lknpd.nalog.ru) — сверка с живым сервисом"
description: "Актуальные пути и HTTP-методы неофициального API lknpd.nalog.ru, проверенные против живого сервиса ФНС: какие методы используют POST вместо GET и каких эндпоинтов нет."
---

# Эндпоинты API `lknpd.nalog.ru`

Базовый URL: `https://lknpd.nalog.ru/api/v1`

Таблица сверена с живым API ФНС **15.08.2026** — проверялись путь, HTTP-метод и
состав полей моделей ответа.

| Эндпоинт | Путь / метод | Модель ответа |
|---|---|---|
| `POST /auth/lkfl`, `POST /auth/token` | Проверено | Проверено |
| `GET /user` | Проверено | Проверено |
| `GET /incomes` | Проверено | Проверено |
| `GET /incomes/summary` | Проверено | Проверено |
| `GET /taxes` | Проверено | Проверено |
| `GET /taxpayer/debts` | Проверено | Проверено |
| `GET /taxpayer/bonus` | Проверено | Проверено |
| `POST /taxes/history` | `POST`, не `GET` | Проверено |
| `POST /taxes/payments` | `POST`, не `GET` | На аккаунте проверки список был пуст |
| `GET /payment-type/table` | Проверено | На аккаунте проверки список был пуст |
| `POST /income` | Проверено | Проверено |
| `POST /cancel` | Проверено | Проверено |
| `GET /receipt/{inn}/{uuid}/json` | Проверено | `description` — массив, не строка |
| `GET /receipt/{inn}/{uuid}/print` | Проверено | Бинарный PDF |

## Чего в API нет (вопреки сторонним клиентам)

- **`GET /payment-type/favorite`** возвращает `404`. В `lknpd-py` метод
  `api.payment_type.favorite()` реализован поверх `table()` по флагу `favorite`.
- **`GET /invoice`** возвращает `405`. Списка счетов, получения по ID и
  аннулирования в API нет — у `api.invoice` только `create()` и `create_multiple()`.

## Устойчивость к изменениям

Все модели Pydantic помечены `extra="allow"`: неизвестные поля не ломают разбор
ответа и сохраняются в `model_extra`, чтобы данные не терялись при обновлении API.

Перепроверить эндпоинты в любой момент можно скриптом
[`examples/smoke.py`](https://github.com/DaDoro/lknpd-py/blob/main/examples/smoke.py) —
он работает только на чтение и ничего не создаёт в налоговой.
