"""Проверка клиента против настоящего API ФНС.

Часть шагов создаёт реальные записи в налоговой, поэтому они выключены по
умолчанию и включаются флагами.

Только чтение (безопасно):
    python examples/smoke.py

С созданием и немедленной отменой тестового чека на 1 ₽:
    python examples/smoke.py --write

Проверка защиты от дублей (создаёт один чек и пробует создать его повторно):
    python examples/smoke.py --write --idempotency
"""

from __future__ import annotations

import argparse
import asyncio
import os
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from lknpd import CancelComment, JsonFileIdempotencyGuard, LknpdClient


def section(title: str) -> None:
    print(f"\n{'=' * 60}\n{title}\n{'=' * 60}")


async def read_only_checks(api: LknpdClient) -> None:
    section("1. Профиль (/user)")
    user = await api.user.get()
    print(f"  ФИО:    {user.display_name}")
    print(f"  ИНН:    {user.inn}")
    print(f"  Статус: {user.status}")

    section("2. Список доходов за 30 дней (/incomes)")
    today = date.today()
    page = await api.income.list(from_=today - timedelta(days=30), to=today, limit=5)
    print(f"  Получено записей: {len(page)}")
    for item in page:
        flag = "аннулирован" if item.is_cancelled else "действует"
        print(f"    {item.operation_time} | {item.total_amount} ₽ | {item.name} | {flag}")

    section("3. Налог к уплате (/taxes)")
    tax = await api.tax.get()
    print(f"  Период:    {tax.tax_period_id}")
    print(f"  К оплате:  {tax.total_for_payment} ₽")
    print(f"  Срок:      {tax.due_date}")
    for region in tax.regions:
        print(f"    {region.name} (ОКТМО {region.oktmo}): {region.total} ₽ до {region.due_date}")

    section("4. Сводка по доходам (/incomes/summary)")
    summary = await api.income.summary(from_=today - timedelta(days=30), to=today)
    print(f"  Доход:        {summary.total_amount} ₽")
    print(f"  Чеков:        {summary.total_receipts} (действует {summary.active_receipts})")
    print(f"  Налог:        {summary.total_taxes} ₽")
    print(f"  Вычет учтён:  {summary.used_tax_deduction} ₽")
    print(f"  К уплате:     {summary.total_taxes_to_pay} ₽")

    section("5. Способы оплаты (/payment-type/table)")
    table = await api.payment_type.table()
    print(f"  Сохранено способов: {len(table)}")
    print(f"  Основной:           {table.favorite}")

    section("6. Задолженность (/taxpayer/debts)")
    debts = await api.taxpayer.debts()
    print(f"  Есть задолженность: {debts.has_debts}")
    print(f"  Не уплачено:        {debts.total_unpaid} ₽")
    print(f"  Число долгов:       {debts.debts_count}")

    section("7. Вычет и лимит (/taxpayer/bonus)")
    bonus = await api.taxpayer.bonus()
    print(f"  Остаток вычета:  {bonus.bonus_amount} ₽")
    print(f"  Доход за год:    {bonus.total_income_amount} ₽")
    print(f"  До лимита:       {bonus.remaining_limit} ₽")
    print(f"  Статус:          {bonus.annual_income_status}")
    for year in sorted(bonus.total_income_by_years):
        entry = bonus.total_income_by_years[year]
        print(f"    {year}: {entry.total_income_amount} ₽")

    section("8. Начисления (/taxes/payments)")
    payments = await api.tax.payments()
    print(f"  Записей: {len(payments)}")
    for charge in payments:
        print(
            f"    {charge.tax_period_id} | {charge.tax_amount} ₽ "
            f"| к уплате {charge.unpaid_amount} ₽"
        )

    section("9. История начислений (/taxes/history)")
    history = await api.tax.history()
    print(f"  Записей: {len(history)}")
    for charge in history:
        status = "оплачено" if charge.is_paid else "не оплачено"
        print(
            f"    {charge.tax_period_id} | {charge.type} | {charge.tax_amount} ₽ "
            f"| вычет {charge.bonus_amount} ₽ | до {charge.due_date} | {status}"
        )


async def write_checks(api: LknpdClient) -> None:
    section("10. Создание тестового чека на 1 ₽")
    income = await api.income.create(
        name="Тестовая услуга (проверка интеграции)",
        amount=Decimal("1.00"),
    )
    uuid = income.approved_receipt_uuid
    print(f"  Чек создан: {uuid}")

    # С этого момента в ФНС висит настоящий чек. Всё, что дальше, обёрнуто в
    # try/finally: любая ошибка ниже не должна оставить его незакрытым.
    try:
        print(f"  Ссылка:     {await api.receipt.print_url(uuid)}")

        section("11. Данные чека (/receipt/{inn}/{uuid}/json)")
        receipt = await api.receipt.json(uuid)
        print(f"  Сумма: {receipt.total_amount} ₽, позиций: {len(receipt.services)}")
    finally:
        section("12. Аннулирование тестового чека")
        cancelled = await api.income.cancel(uuid, CancelComment.MISTAKE)
        print(f"  Аннулирован: {cancelled.approved_receipt_uuid}")
        print(f"  Причина:     {cancelled.cancellation_info}")


async def idempotency_check(api: LknpdClient, uuid_holder: list[str]) -> None:
    section("13. Защита от дублей: повтор с тем же ключом")
    key = "smoke-test-idempotency"
    first = await api.income.create(
        name="Тест идемпотентности", amount=Decimal("1.00"), idempotency_key=key
    )
    # UUID регистрируется для отмены сразу, до любых дальнейших действий.
    uuid_holder.append(first.approved_receipt_uuid)
    print(f"  Первый вызов:  {first.approved_receipt_uuid}")

    second = await api.income.create(
        name="Тест идемпотентности", amount=Decimal("1.00"), idempotency_key=key
    )
    print(f"  Второй вызов:  {second.approved_receipt_uuid}")

    if first.approved_receipt_uuid == second.approved_receipt_uuid:
        print("  РЕЗУЛЬТАТ: дубль не создан")
    else:
        print("  РЕЗУЛЬТАТ: ОШИБКА — создано два разных чека!")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="создать и отменить чек на 1 ₽")
    parser.add_argument("--idempotency", action="store_true", help="проверить защиту от дублей")
    args = parser.parse_args()

    try:
        inn = os.environ["LKNPD_INN"]
        password = os.environ["LKNPD_PASSWORD"]
    except KeyError as exc:
        raise SystemExit(f"Не задана переменная окружения {exc}") from exc

    guard_path = Path(tempfile.gettempdir()) / "lknpd-smoke-idempotency.json"
    guard_path.unlink(missing_ok=True)

    async with LknpdClient(
        inn=inn, password=password, guard=JsonFileIdempotencyGuard(guard_path)
    ) as api:
        await read_only_checks(api)

        if args.write:
            await write_checks(api)

        if args.write and args.idempotency:
            created: list[str] = []
            try:
                await idempotency_check(api, created)
            finally:
                for uuid in created:
                    await api.income.cancel(uuid, CancelComment.MISTAKE)
                    print(f"  Тестовый чек {uuid} аннулирован")

    guard_path.unlink(missing_ok=True)
    print("\nПроверка завершена.")


if __name__ == "__main__":
    asyncio.run(main())
