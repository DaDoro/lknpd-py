"""Тесты профиля, чеков, налогов, счетов и способов оплаты."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import ClassVar

import httpx
import pytest
import respx

from lknpd import LknpdClient
from lknpd.config import ClientConfig
from lknpd.exceptions import LknpdResponseError, LknpdTransportError
from lknpd.transport.storage import InMemoryTokenStorage
from tests.conftest import BASE_URL, TEST_INN, auth_response


@pytest.fixture
def login_route() -> respx.Route:
    return respx.post(f"{BASE_URL}/auth/lkfl").mock(
        return_value=httpx.Response(200, json=auth_response())
    )


def make_client(config: ClientConfig) -> LknpdClient:
    return LknpdClient(
        inn=TEST_INN, password="secret", storage=InMemoryTokenStorage(), config=config
    )


class TestUser:
    @respx.mock
    async def test_get(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": 1,
                    "inn": TEST_INN,
                    "displayName": "Иванов Иван Иванович",
                    "status": "ACTIVE",
                    "registrationDate": "2024-01-15T00:00:00Z",
                    "snils": "123-456-789 00",
                },
            )
        )
        async with make_client(config) as api:
            user = await api.user.get()

        assert user.inn == TEST_INN
        assert user.display_name == "Иванов Иван Иванович"
        assert user.registration_date is not None
        assert user.registration_date.year == 2024

    @respx.mock
    async def test_repr_hides_snils(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(200, json={"inn": TEST_INN, "snils": "123-456-789 00"})
        )
        async with make_client(config) as api:
            user = await api.user.get()
        assert "123-456-789" not in repr(user)

    @respx.mock
    async def test_unknown_fields_preserved(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Новое поле ФНС не должно ломать разбор и не должно теряться."""
        respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(200, json={"inn": TEST_INN, "brandNewField": "значение"})
        )
        async with make_client(config) as api:
            user = await api.user.get()
        assert user.model_extra is not None
        assert user.model_extra["brandNewField"] == "значение"


class TestReceipt:
    @respx.mock
    async def test_print_url_uses_inn_from_profile(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        async with make_client(config) as api:
            url = await api.receipt.print_url("uuid-1")
        assert url == f"{BASE_URL}/receipt/{TEST_INN}/uuid-1/print"

    @respx.mock
    async def test_json(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/receipt/{TEST_INN}/uuid-1/json").mock(
            return_value=httpx.Response(
                200,
                json={
                    "approvedReceiptUuid": "uuid-1",
                    "totalAmount": 1500.0,
                    "services": [{"name": "Услуга", "amount": 1500.0, "quantity": 1}],
                },
            )
        )
        async with make_client(config) as api:
            receipt = await api.receipt.json("uuid-1")

        assert receipt.total_amount == Decimal("1500.00")
        assert receipt.services[0].name == "Услуга"
        assert receipt.is_cancelled is False

    @respx.mock
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ([], []),
            (["строка 1", "строка 2"], ["строка 1", "строка 2"]),
            # Живой API отдаёт массив, но одиночная строка не должна ломать разбор.
            ("одна строка", ["одна строка"]),
            (None, []),
        ],
    )
    async def test_description_is_a_list(
        self,
        config: ClientConfig,
        login_route: respx.Route,
        raw: object,
        expected: list[str],
    ) -> None:
        respx.get(f"{BASE_URL}/receipt/{TEST_INN}/uuid-1/json").mock(
            return_value=httpx.Response(200, json={"description": raw})
        )
        async with make_client(config) as api:
            receipt = await api.receipt.json("uuid-1")
        assert receipt.description == expected

    @respx.mock
    async def test_download_print(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/receipt/{TEST_INN}/uuid-1/print").mock(
            return_value=httpx.Response(200, content=b"%PDF-1.4 fake")
        )
        async with make_client(config) as api:
            content = await api.receipt.download_print("uuid-1")
        assert content.startswith(b"%PDF")

    @respx.mock
    async def test_missing_inn_raises_clear_error(self, config: ClientConfig) -> None:
        """Без ИНН в профиле путь чека не построить — ошибка должна быть внятной."""
        respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(
                200, json={"token": "t", "tokenExpireIn": "2030-01-01T00:00:00Z"}
            )
        )
        client = LknpdClient(refresh_token="r", storage=InMemoryTokenStorage(), config=config)
        async with client:
            with pytest.raises(LknpdResponseError, match="не вернула ИНН"):
                await client.receipt.print_url("uuid-1")


class TestTax:
    # Форма ответа снята с живого API; значения синтетические.
    REAL_TAXES_RESPONSE: ClassVar[dict[str, object]] = {
        "taxPeriodId": 202501,
        "totalForPayment": 1234.56,
        "total": 1234.56,
        "tax": 1234.56,
        "debt": 0.0,
        "overpayment": 0.0,
        "penalty": 0.0,
        "nominalTax": 1234.56,
        "nominalOverpayment": 0.0,
        "lastPaymentAmount": None,
        "lastPaymentDate": None,
        "partnersPayments": 0.0,
        "ens": {
            "overpayment": 0,
            "debt": 0,
            "totalForPayment": 1234.56,
            "futureTotalForPayment": 1234.56,
        },
        "regions": [
            {
                "oktmo": "00000000",
                "name": "Тестовая область",
                "dueDate": "2025-02-28",
                "total": 1234.56,
                "tax": 1234.56,
                "debt": 0,
                "overpayment": 0,
                "penalty": 0,
                "nominalTax": 1234.56,
                "nominalOverpayment": 0,
            }
        ],
    }

    @respx.mock
    async def test_get(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/taxes").mock(
            return_value=httpx.Response(200, json=self.REAL_TAXES_RESPONSE)
        )
        async with make_client(config) as api:
            tax = await api.tax.get()

        assert tax.tax_period_id == 202501
        assert tax.total_for_payment == Decimal("1234.56")
        assert tax.tax == Decimal("1234.56")
        assert tax.debt == Decimal("0.0")
        assert tax.last_payment_date is None

        assert tax.ens is not None
        assert tax.ens.future_total_for_payment == Decimal("1234.56")

        assert len(tax.regions) == 1
        region = tax.regions[0]
        assert region.oktmo == "00000000"
        assert region.name == "Тестовая область"
        assert region.due_date == date(2025, 2, 28)

    @respx.mock
    async def test_due_date_takes_earliest_region(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/taxes").mock(
            return_value=httpx.Response(
                200,
                json={
                    "regions": [
                        {"oktmo": "1", "dueDate": "2025-03-28"},
                        {"oktmo": "2", "dueDate": "2025-02-28"},
                    ]
                },
            )
        )
        async with make_client(config) as api:
            tax = await api.tax.get()
        assert tax.due_date == date(2025, 2, 28)

    @respx.mock
    async def test_due_date_none_without_regions(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/taxes").mock(return_value=httpx.Response(200, json={}))
        async with make_client(config) as api:
            tax = await api.tax.get()
        assert tax.due_date is None

    @respx.mock
    async def test_payments_uses_post_with_filters(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Эндпоинт принимает POST: на GET живой API отвечает 405."""
        import json as json_module

        route = respx.post(f"{BASE_URL}/taxes/payments").mock(
            return_value=httpx.Response(200, json={"records": []})
        )
        async with make_client(config) as api:
            payments = await api.tax.payments(oktmo="00000000", only_paid=True)

        assert payments == []
        body = json_module.loads(route.calls.last.request.read().decode())
        assert body == {"oktmo": "00000000", "onlyPaid": True}

    @respx.mock
    async def test_history_uses_post(self, config: ClientConfig, login_route: respx.Route) -> None:
        """Форма ответа снята с живого API; значения синтетические."""
        import json as json_module

        route = respx.post(f"{BASE_URL}/taxes/history").mock(
            return_value=httpx.Response(
                200,
                json={
                    "records": [
                        {
                            "taxPeriodId": 202501,
                            "taxAmount": 1234.56,
                            "bonusAmount": 411.52,
                            "paidAmount": 0,
                            "taxBaseAmount": None,
                            "chargeDate": "2025-02-10",
                            "dueDate": "2025-02-28",
                            "oktmo": "00000000",
                            "regionName": "Тестовая область",
                            "kbk": "18210506000011000110",
                            "taxOrganCode": "0000",
                            "type": "ACCRUED",
                            "krsbTaxChargeId": 100000001,
                            "receiptCount": 12,
                        }
                    ]
                },
            )
        )
        async with make_client(config) as api:
            history = await api.tax.history()

        assert len(history) == 1
        charge = history[0]
        assert charge.tax_period_id == 202501
        assert charge.tax_amount == Decimal("1234.56")
        assert charge.bonus_amount == Decimal("411.52")
        assert charge.charge_date == date(2025, 2, 10)
        assert charge.due_date == date(2025, 2, 28)
        assert charge.region_name == "Тестовая область"
        assert charge.type == "ACCRUED"
        assert charge.receipt_count == 12
        assert charge.tax_base_amount is None

        # Ничего не уплачено — начисление висит целиком.
        assert charge.unpaid_amount == Decimal("1234.56")
        assert charge.is_paid is False

        assert json_module.loads(route.calls.last.request.read().decode()) == {"oktmo": None}

    @respx.mock
    async def test_fully_paid_charge(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.post(f"{BASE_URL}/taxes/history").mock(
            return_value=httpx.Response(
                200, json={"records": [{"taxAmount": 100.0, "paidAmount": 100.0}]}
            )
        )
        async with make_client(config) as api:
            history = await api.tax.history()
        assert history[0].unpaid_amount == Decimal("0")
        assert history[0].is_paid is True

    @respx.mock
    async def test_debts(self, config: ClientConfig, login_route: respx.Route) -> None:
        """Форма ответа снята с живого API: `debts` — счётчик, а не список."""
        respx.get(f"{BASE_URL}/taxpayer/debts").mock(
            return_value=httpx.Response(
                200, json={"hasDebts": False, "totalUnpaid": 1234.56, "debts": 0}
            )
        )
        async with make_client(config) as api:
            debts = await api.taxpayer.debts()

        assert debts.has_debts is False
        assert debts.total_unpaid == Decimal("1234.56")
        assert debts.debts_count == 0

    @respx.mock
    async def test_bonus(self, config: ClientConfig, login_route: respx.Route) -> None:
        """Форма ответа снята с живого API; значения синтетические."""
        respx.get(f"{BASE_URL}/taxpayer/bonus").mock(
            return_value=httpx.Response(
                200,
                json={
                    "bonusAmount": 10000.0,
                    "totalIncomeAmount": 25000,
                    "maxTotalIncomeThresholdExceeded": False,
                    "annualIncomeThreshold": 2400000,
                    "availableIncomeToExceedThreshold": 2375000,
                    "annualIncomeStatus": "NORMAL",
                    "updatedTime": "2025-01-15T10:00:00.000000Z",
                    "totalIncomeByYears": {
                        "2024": {
                            "totalIncomeAmount": 0,
                            "annualIncomeThreshold": 2400000,
                            "availableIncomeToExceedThreshold": 2400000,
                            "annualIncomeStatus": "NORMAL",
                            "updatedTime": "2024-01-10T10:00:00.000000Z",
                        },
                        "2026": {
                            "totalIncomeAmount": 25000,
                            "annualIncomeThreshold": 2400000,
                            "availableIncomeToExceedThreshold": 2375000,
                            "annualIncomeStatus": "NORMAL",
                            "updatedTime": "2025-01-15T10:00:00.000000Z",
                        },
                    },
                    "teenBonusAmount": None,
                    "teenBonusUpdatedTime": None,
                },
            )
        )
        async with make_client(config) as api:
            bonus = await api.taxpayer.bonus()

        assert bonus.bonus_amount == Decimal("10000.0")
        assert bonus.annual_income_status == "NORMAL"
        assert bonus.max_total_income_threshold_exceeded is False
        assert bonus.teen_bonus_amount is None
        assert bonus.updated_time is not None

        # Значение берётся из ответа ФНС, а не пересчитывается.
        assert bonus.remaining_limit == Decimal("2375000")

        assert set(bonus.total_income_by_years) == {"2024", "2026"}
        year = bonus.income_for_year(2026)
        assert year is not None
        assert year.total_income_amount == Decimal("25000")
        assert year.remaining_limit == Decimal("2375000")
        assert bonus.income_for_year(1999) is None

    @respx.mock
    async def test_remaining_limit_falls_back_to_calculation(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Без поля ФНС остаток считается из порога и дохода."""
        respx.get(f"{BASE_URL}/taxpayer/bonus").mock(
            return_value=httpx.Response(
                200, json={"totalIncomeAmount": 400000, "annualIncomeThreshold": 2400000}
            )
        )
        async with make_client(config) as api:
            bonus = await api.taxpayer.bonus()
        assert bonus.remaining_limit == Decimal("2000000")

    @respx.mock
    async def test_remaining_limit_none_when_unknown(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/taxpayer/bonus").mock(
            return_value=httpx.Response(200, json={"bonusAmount": 10000.0})
        )
        async with make_client(config) as api:
            bonus = await api.taxpayer.bonus()
        assert bonus.remaining_limit is None


class TestPaymentType:
    @respx.mock
    async def test_table_from_bare_array(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/payment-type/table").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {"id": 1, "type": "ACCOUNT", "bankName": "Банк", "favorite": False},
                    {"id": 2, "type": "PHONE", "phone": "+79990000000", "favorite": True},
                ],
            )
        )
        async with make_client(config) as api:
            table = await api.payment_type.table()

        assert len(table) == 2
        assert table.favorite is not None
        assert table.favorite.id == 2

    @respx.mock
    async def test_table_from_items_object(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/payment-type/table").mock(
            return_value=httpx.Response(200, json={"items": [{"id": 1}]})
        )
        async with make_client(config) as api:
            table = await api.payment_type.table()
        assert len(table) == 1

    @respx.mock
    async def test_favorite_comes_from_table(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Отдельного эндпоинта нет — основной способ берётся из перечня."""
        route = respx.get(f"{BASE_URL}/payment-type/table").mock(
            return_value=httpx.Response(
                200,
                json=[
                    {"id": 1, "favorite": False},
                    {"id": 2, "favorite": True},
                ],
            )
        )
        async with make_client(config) as api:
            favorite = await api.payment_type.favorite()

        assert favorite is not None
        assert favorite.id == 2
        assert route.called

    @respx.mock
    async def test_favorite_none_when_empty(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/payment-type/table").mock(return_value=httpx.Response(200, json=[]))
        async with make_client(config) as api:
            assert await api.payment_type.favorite() is None


class TestInvoice:
    @respx.mock
    async def test_create(self, config: ClientConfig, login_route: respx.Route) -> None:
        import json

        route = respx.post(f"{BASE_URL}/invoice").mock(
            return_value=httpx.Response(200, json={"id": 42})
        )
        async with make_client(config) as api:
            invoice = await api.invoice.create("Услуга", "2500")

        assert invoice.identifier == "42"
        body = json.loads(route.calls.last.request.read().decode())
        assert body["totalAmount"] == 2500.0
        assert body["services"][0]["quantity"] == 1
        assert body["paymentType"] == "ACCOUNT"

    @respx.mock
    async def test_create_is_not_retried(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Повтор по таймауту выставил бы покупателю второй счёт."""
        route = respx.post(f"{BASE_URL}/invoice").mock(side_effect=httpx.ReadTimeout("timeout"))
        async with make_client(config) as api:
            with pytest.raises(LknpdTransportError):
                await api.invoice.create("Услуга", "2500")
        assert route.call_count == 1


class TestClientLifecycle:
    def test_requires_credentials(self, config: ClientConfig) -> None:
        with pytest.raises(ValueError, match="пароль, либо refresh_token"):
            LknpdClient(inn=TEST_INN, config=config)

    def test_repr_has_no_secrets(self, config: ClientConfig) -> None:
        client = LknpdClient(inn=TEST_INN, password="очень-секретный", config=config)
        assert "очень-секретный" not in repr(client)

    @respx.mock
    async def test_authenticate_exposes_refresh_token(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        async with make_client(config) as api:
            await api.authenticate()
            assert api.refresh_token == "refresh-token-1"
            assert api.inn == TEST_INN

    @respx.mock
    async def test_external_http_client_not_closed(self, config: ClientConfig) -> None:
        from lknpd.transport.http import build_http_client

        external = build_http_client(config)
        client = LknpdClient(inn=TEST_INN, password="secret", http_client=external, config=config)
        await client.aclose()
        assert not external.is_closed
        await external.aclose()

    @respx.mock
    async def test_logout_clears_state(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        storage = InMemoryTokenStorage()
        client = LknpdClient(inn=TEST_INN, password="secret", storage=storage, config=config)
        async with client:
            await client.authenticate()
            assert storage.load() is not None
            client.logout()
            assert storage.load() is None
            assert client.refresh_token is None
