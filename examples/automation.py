"""Пример для автоматической отправки чеков из службы или по расписанию.

Показывает три вещи, обязательные для несопровождаемого запуска:

1. ``JsonFileTokenStorage`` — device_id и refresh-токен переживают перезапуск,
   ФНС не видит новое устройство при каждом запуске.
2. ``JsonFileIdempotencyGuard`` — обрыв связи не приводит к двойному чеку.
3. Обработка ``LknpdDuplicateRiskError`` — единственный случай, требующий
   ручного вмешательства.

Запуск:
    python examples/automation.py
"""

from __future__ import annotations

import asyncio
import logging
import os
from decimal import Decimal

from lknpd import (
    JsonFileIdempotencyGuard,
    JsonFileTokenStorage,
    LknpdClient,
    LknpdDuplicateRiskError,
    LknpdError,
)

STATE_DIR = os.path.expanduser("~/.lknpd")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("automation")


async def register_payment(api: LknpdClient, order_id: str, amount: Decimal) -> str | None:
    """Регистрирует доход по заказу. Повторный вызов с тем же order_id безопасен.

    Returns:
        UUID чека или ``None``, если требуется ручная проверка.
    """
    try:
        income = await api.income.create(
            name=f"Оплата заказа №{order_id}",
            amount=amount,
            # Ключ идемпотентности — идентификатор заказа из вашей системы.
            idempotency_key=f"order-{order_id}",
        )
    except LknpdDuplicateRiskError:
        # Предыдущая попытка оборвалась, и чек не нашёлся в ФНС.
        # Автоматический повтор здесь запрещён — можно создать дубль.
        logger.error("Заказ %s требует ручной проверки в кабинете ФНС", order_id)
        return None
    except LknpdError:
        logger.exception("Не удалось зарегистрировать доход по заказу %s", order_id)
        raise

    logger.info("Заказ %s: чек %s", order_id, income.approved_receipt_uuid)
    return income.approved_receipt_uuid


async def main() -> None:
    client = LknpdClient(
        inn=os.environ["LKNPD_INN"],
        password=os.environ["LKNPD_PASSWORD"],
        storage=JsonFileTokenStorage(f"{STATE_DIR}/session.json"),
        guard=JsonFileIdempotencyGuard(f"{STATE_DIR}/idempotency.json"),
    )

    async with client as api:
        # Проверяем учётные данные на старте, а не в момент первого чека.
        await api.authenticate()

        # Полезно сохранить refresh-токен: с ним пароль на сервере не нужен,
        # достаточно LknpdClient.from_refresh_token(...).
        logger.info("refresh-токен получен и сохранён в %s", STATE_DIR)

        pending_orders = [("1001", Decimal("1500.00")), ("1002", Decimal("2300.50"))]
        for order_id, amount in pending_orders:
            await register_payment(api, order_id, amount)

        bonus = await api.taxpayer.bonus()
        if bonus.remaining_limit is not None:
            logger.info("До годового лимита осталось %s ₽", bonus.remaining_limit)


if __name__ == "__main__":
    asyncio.run(main())
