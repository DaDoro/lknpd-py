# Changelog

## 0.1.1 — 2026-12-20

- Подготовка пакета к публикации на PyPI (`pip install lknpd-py`).
- Расширены метаданные `pyproject.toml`: `authors`, `keywords`, `[project.urls]`, классификаторы (включая Python 3.14), SPDX-лицензия PEP 639.
- Добавлены GitHub Actions workflows: CI (pytest, mypy, ruff, проверка сборки) и публикация на PyPI через Trusted Publishing.
- Обновлены `README.md` и `docs/INTEGRATION.md` под установку из PyPI; добавлены разделы преимуществ и FAQ.

## 0.1.0 — 2026-08-15

- Первый публичный релиз асинхронного клиента неофициального API ФНС «Мой налог» (`lknpd.nalog.ru`).
- Доходы (`create`, `create_multiple`, `cancel`, `list`, `iterate`, `summary`), чеки (`print_url`, `json`, `download_print`), профиль, налоги, бонус/лимит, счета на оплату, способы оплаты.
- Работа только с `Decimal` (запрет `float`), защита от дублей чеков (`JsonFileIdempotencyGuard`), файловое хранение сессии (`JsonFileTokenStorage`) и работа по `refresh_token`.
