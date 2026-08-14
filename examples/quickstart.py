"""Базовый пример: регистрация чека и получение ссылки на него.

Запуск:
    set LKNPD_INN=123456789012
    set LKNPD_PASSWORD=...
    python examples/quickstart.py

ВНИМАНИЕ: скрипт создаёт настоящий чек в ФНС.
"""

from __future__ import annotations

import asyncio
import os
from decimal import Decimal

from lknpd import CancelComment, LknpdClient


async def main() -> None:
    inn = os.environ["LKNPD_INN"]
    password = os.environ["LKNPD_PASSWORD"]

    async with LknpdClient(inn=inn, password=password) as api:
        user = await api.user.get()
        print(f"Вход выполнен: {user.display_name} (ИНН {user.inn})")

        income = await api.income.create(
            name="Консультационные услуги",
            amount=Decimal("100.00"),
            quantity=1,
        )
        print(f"Чек зарегистрирован: {income.approved_receipt_uuid}")
        print(f"Ссылка для покупателя: {await api.receipt.print_url(income.approved_receipt_uuid)}")

        # Тестовый чек лучше сразу аннулировать.
        answer = input("Аннулировать этот чек? [y/N] ").strip().lower()
        if answer == "y":
            await api.income.cancel(income.approved_receipt_uuid, CancelComment.MISTAKE)
            print("Чек аннулирован")


if __name__ == "__main__":
    asyncio.run(main())
