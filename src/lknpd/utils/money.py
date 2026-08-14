"""Денежная арифметика.

Единственное место, где считаются суммы чека. Правила:

1. ``float`` не принимается. ``Decimal(0.1)`` даёт
   ``0.1000000000000000055511151231257827021181583404541015625`` — такие суммы
   уходят в ФНС и расходятся с ожидаемыми копейками.
2. Округление — ``ROUND_HALF_UP`` до 2 знаков (бухгалтерское, а не банковское:
   ``0.005 -> 0.01``).
3. ``totalAmount`` считается как сумма **уже округлённых** позиций. Если сначала
   сложить точные значения, а потом округлить, результат может разойтись с
   суммой строк чека на копейку, и ФНС отклонит документ.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["MoneyLike", "calc_total", "line_total", "quantize_money", "to_money"]

#: Что принимается как денежная величина. ``float`` намеренно исключён.
MoneyLike = Decimal | int | str

_CENTS = Decimal("0.01")


def to_money(value: MoneyLike) -> Decimal:
    """Приводит значение к :class:`~decimal.Decimal` без потери точности.

    Args:
        value: Сумма как ``Decimal``, ``int`` или строка (``"1500.00"``).

    Returns:
        Точное десятичное представление суммы, ещё не округлённое.

    Raises:
        TypeError: Передан ``float`` или неподдерживаемый тип.
        ValueError: Строку не удалось разобрать как число.
    """
    if isinstance(value, bool):
        raise TypeError("Сумма не может быть bool")
    if isinstance(value, float):
        raise TypeError(
            "float недопустим для денежных сумм — двоичное представление теряет копейки. "
            f"Используйте Decimal('{value!r}') или строку: to_money('{value}')."
        )
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        try:
            result = Decimal(value.strip().replace(",", "."))
        except InvalidOperation as exc:
            raise ValueError(f"Не удалось разобрать сумму: {value!r}") from exc
    else:
        raise TypeError(f"Неподдерживаемый тип суммы: {type(value).__name__}")

    if not result.is_finite():
        raise ValueError(f"Сумма должна быть конечным числом, получено {result}")
    return result


def quantize_money(value: MoneyLike) -> Decimal:
    """Округляет сумму до копеек по ``ROUND_HALF_UP``."""
    return to_money(value).quantize(_CENTS, rounding=ROUND_HALF_UP)


def line_total(amount: MoneyLike, quantity: MoneyLike) -> Decimal:
    """Считает стоимость позиции: округлённая цена × количество, снова округлённое.

    Цена округляется **до** умножения — в чеке ФНС видит именно округлённую цену
    за единицу, и произведение должно сходиться с ней.
    """
    unit_price = quantize_money(amount)
    return quantize_money(unit_price * to_money(quantity))


def calc_total(line_totals: Iterable[Decimal]) -> Decimal:
    """Суммирует уже посчитанные стоимости позиций.

    На вход подаются результаты :func:`line_total`, поэтому дополнительного
    округления суммы не требуется — оно лишь зафиксирует масштаб в 2 знака.
    """
    total = sum(line_totals, start=Decimal(0))
    return quantize_money(total)
