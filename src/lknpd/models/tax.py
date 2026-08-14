"""Модели налоговых начислений, задолженности и вычета.

Состав полей снят с ответов живого API 15.08.2026. Исключение оговорено в
docstring соответствующей модели.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import Field

from lknpd.models.base import ApiDateTime, LknpdModel, Money

__all__ = [
    "IncomeThreshold",
    "TaxBonus",
    "TaxCharge",
    "TaxDebts",
    "TaxEns",
    "TaxRecord",
    "TaxRegion",
    "YearIncome",
]


class TaxRegion(LknpdModel):
    """Начисление по региону постановки на учёт."""

    oktmo: str | None = None
    name: str | None = None
    due_date: date | None = None
    total: Money | None = None
    tax: Money | None = None
    debt: Money | None = None
    overpayment: Money | None = None
    penalty: Money | None = None
    nominal_tax: Money | None = None
    nominal_overpayment: Money | None = None


class TaxEns(LknpdModel):
    """Состояние единого налогового счёта (ЕНС)."""

    total_for_payment: Money | None = None
    future_total_for_payment: Money | None = None
    overpayment: Money | None = None
    debt: Money | None = None


class TaxRecord(LknpdModel):
    """Сводка по налогу — ``GET /taxes``.

    ``total_for_payment`` — сумма, которую ФНС показывает как «к оплате»;
    остальные поля раскладывают её на составляющие.
    """

    tax_period_id: int | None = None
    total_for_payment: Money | None = None
    total: Money | None = None
    tax: Money | None = None
    debt: Money | None = None
    overpayment: Money | None = None
    penalty: Money | None = None
    nominal_tax: Money | None = None
    nominal_overpayment: Money | None = None
    partners_payments: Money | None = None
    last_payment_amount: Money | None = None
    last_payment_date: ApiDateTime | None = None
    ens: TaxEns | None = None
    regions: list[TaxRegion] = Field(default_factory=list)

    @property
    def due_date(self) -> date | None:
        """Ближайший срок уплаты среди регионов."""
        dates = [region.due_date for region in self.regions if region.due_date is not None]
        return min(dates) if dates else None


class TaxCharge(LknpdModel):
    """Налоговое начисление — элемент ``records`` в ответах налоговых разделов.

    Форма подтверждена ответом ``POST /taxes/history``. ``POST /taxes/payments``
    отдаёт ту же обёртку ``{"records": [...]}``; на проверенном аккаунте список
    был пуст, поэтому совпадение формы для него предполагается, но не доказано.
    """

    tax_period_id: int | None = None
    type: str | None = None
    tax_amount: Money | None = None
    bonus_amount: Money | None = None
    paid_amount: Money | None = None
    tax_base_amount: Money | None = None
    charge_date: date | None = None
    due_date: date | None = None
    oktmo: str | None = None
    region_name: str | None = None
    kbk: str | None = None
    tax_organ_code: str | None = None
    krsb_tax_charge_id: int | None = None
    receipt_count: int | None = None

    @property
    def unpaid_amount(self) -> Decimal | None:
        """Остаток к уплате по начислению."""
        if self.tax_amount is None:
            return None
        return self.tax_amount - (self.paid_amount or Decimal(0))

    @property
    def is_paid(self) -> bool | None:
        """Погашено ли начисление полностью."""
        unpaid = self.unpaid_amount
        return None if unpaid is None else unpaid <= 0


class TaxDebts(LknpdModel):
    """Задолженность налогоплательщика — ``GET /taxpayer/debts``.

    ``debts_count`` приходит под именем ``debts`` и содержит **число**
    задолженностей, а не их список.
    """

    has_debts: bool | None = None
    total_unpaid: Money | None = None
    debts_count: int | None = Field(default=None, alias="debts")


class IncomeThreshold(LknpdModel):
    """Годовой доход относительно лимита НПД (2,4 млн ₽)."""

    total_income_amount: Money | None = None
    annual_income_threshold: Money | None = None
    available_income_to_exceed_threshold: Money | None = None
    max_total_income_threshold_exceeded: bool | None = None
    annual_income_status: str | None = None
    updated_time: ApiDateTime | None = None

    @property
    def remaining_limit(self) -> Decimal | None:
        """Сколько ещё можно заработать до лимита.

        Предпочитается значение самой ФНС; расчёт из порога и дохода — запасной
        путь на случай, если поле в ответе отсутствует.
        """
        if self.available_income_to_exceed_threshold is not None:
            return self.available_income_to_exceed_threshold
        if self.annual_income_threshold is None or self.total_income_amount is None:
            return None
        return self.annual_income_threshold - self.total_income_amount


class YearIncome(IncomeThreshold):
    """Доход за конкретный календарный год."""


class TaxBonus(IncomeThreshold):
    """Налоговый вычет и лимит дохода — ``GET /taxpayer/bonus``.

    Разбивка по годам приходит словарём, где ключ — год строкой
    (``{"2024": {...}, "2025": {...}}``), а не массивом.
    """

    bonus_amount: Money | None = None
    teen_bonus_amount: Money | None = None
    teen_bonus_updated_time: ApiDateTime | None = None
    total_income_by_years: dict[str, YearIncome] = Field(default_factory=dict)

    def income_for_year(self, year: int | str) -> YearIncome | None:
        """Возвращает разбивку за конкретный год."""
        return self.total_income_by_years.get(str(year))
