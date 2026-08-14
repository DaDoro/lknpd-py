"""Тесты денежной арифметики."""

from __future__ import annotations

from decimal import Decimal

import pytest

from lknpd.utils.money import calc_total, line_total, quantize_money, to_money


class TestToMoney:
    def test_float_is_rejected(self) -> None:
        with pytest.raises(TypeError, match="float недопустим"):
            to_money(0.1)  # type: ignore[arg-type]

    def test_bool_is_rejected(self) -> None:
        with pytest.raises(TypeError, match="bool"):
            to_money(True)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (Decimal("1500.00"), Decimal("1500.00")),
            (1500, Decimal("1500")),
            ("1500.55", Decimal("1500.55")),
            ("  1500.55  ", Decimal("1500.55")),
            ("1500,55", Decimal("1500.55")),
        ],
    )
    def test_accepted_forms(self, value: object, expected: Decimal) -> None:
        assert to_money(value) == expected  # type: ignore[arg-type]

    def test_exact_decimal_arithmetic(self) -> None:
        # Ровно тот случай, ради которого float запрещён.
        assert to_money("0.1") + to_money("0.2") == Decimal("0.3")

    def test_garbage_string(self) -> None:
        with pytest.raises(ValueError, match="Не удалось разобрать сумму"):
            to_money("не число")

    @pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
    def test_non_finite_rejected(self, value: str) -> None:
        with pytest.raises(ValueError, match="конечным числом"):
            to_money(value)


class TestQuantize:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("0.005", "0.01"),  # ROUND_HALF_UP, а не банковское округление
            ("0.015", "0.02"),
            ("0.014", "0.01"),
            ("1500", "1500.00"),
            ("33.333", "33.33"),
        ],
    )
    def test_rounding(self, value: str, expected: str) -> None:
        assert quantize_money(value) == Decimal(expected)

    def test_banker_rounding_is_not_used(self) -> None:
        # Банковское округление дало бы 0.02 и 0.04 соответственно.
        assert quantize_money("0.025") == Decimal("0.03")
        assert quantize_money("0.045") == Decimal("0.05")


class TestTotals:
    def test_line_total_rounds_price_before_multiplying(self) -> None:
        # 33.333 -> 33.33, затем 33.33 * 3 = 99.99.
        # Если умножить до округления, вышло бы 99.999 -> 100.00 и сумма
        # разошлась бы со строкой чека.
        assert line_total("33.333", 3) == Decimal("99.99")

    def test_total_equals_sum_of_lines(self) -> None:
        lines = [line_total("33.333", 3), line_total("0.005", 1)]
        assert calc_total(lines) == Decimal("100.00")
        assert calc_total(lines) == sum(lines)

    def test_fractional_quantity(self) -> None:
        assert line_total("10.00", "2.5") == Decimal("25.00")

    def test_empty_total_is_zero(self) -> None:
        assert calc_total([]) == Decimal("0.00")
