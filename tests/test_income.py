"""Тесты регистрации доходов, аннулирования и списков."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest
import respx

from lknpd import (
    CancelComment,
    IncomeClient,
    IncomeItem,
    InMemoryIdempotencyGuard,
    LknpdClient,
    PaymentType,
    SortBy,
)
from lknpd.config import ClientConfig
from lknpd.exceptions import LknpdDuplicateRiskError, LknpdTransportError, LknpdValidationError
from lknpd.transport.storage import InMemoryTokenStorage
from tests.conftest import BASE_URL, TEST_INN, auth_response

MSK = timezone(timedelta(hours=3))


@pytest.fixture
def login_route() -> respx.Route:
    return respx.post(f"{BASE_URL}/auth/lkfl").mock(
        return_value=httpx.Response(200, json=auth_response())
    )


def make_client(config: ClientConfig, *, guard: object | None = None) -> LknpdClient:
    return LknpdClient(
        inn=TEST_INN,
        password="secret",
        storage=InMemoryTokenStorage(),
        guard=guard,  # type: ignore[arg-type]
        config=config,
    )


def last_body(route: respx.Route) -> dict:
    return json.loads(route.calls.last.request.read().decode())


class TestCreateIncome:
    @respx.mock
    async def test_single_item(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        async with make_client(config) as api:
            income = await api.income.create("Консультация", Decimal("1500.00"))

        assert income.approved_receipt_uuid == "uuid-1"
        assert income.id == "uuid-1"

        body = last_body(route)
        assert body["paymentType"] == "CASH"
        assert body["totalAmount"] == 1500.0
        assert body["services"] == [{"name": "Консультация", "amount": 1500.0, "quantity": 1}]
        assert body["client"] == {
            "contactPhone": None,
            "displayName": None,
            "inn": None,
            "incomeType": "FROM_INDIVIDUAL",
        }

    @respx.mock
    async def test_total_equals_sum_of_lines(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """totalAmount обязан сходиться со строками, иначе ФНС отклонит чек."""
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        items = [
            IncomeItem("Услуга А", Decimal("33.333"), 3),
            IncomeItem("Услуга Б", "0.005", 1),
        ]
        async with make_client(config) as api:
            await api.income.create_multiple(items)

        body = last_body(route)
        line_sum = sum(s["amount"] * s["quantity"] for s in body["services"])
        assert body["totalAmount"] == pytest.approx(line_sum)
        assert body["totalAmount"] == 100.0

    @respx.mock
    async def test_fractional_quantity_is_number_not_string(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        async with make_client(config) as api:
            await api.income.create("Ткань", "100", quantity="2.5")

        service = last_body(route)["services"][0]
        assert service["quantity"] == 2.5
        assert isinstance(service["quantity"], float)

    @respx.mock
    async def test_operation_time_is_preserved(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Переданное время расчёта не подменяется концом суток."""
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        moment = datetime(2026, 8, 15, 9, 15, 0, tzinfo=MSK)
        async with make_client(config) as api:
            await api.income.create("Услуга", "100", operation_time=moment)

        assert last_body(route)["operationTime"] == "2026-08-15T09:15:00+03:00"

    @respx.mock
    async def test_date_becomes_noon(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        async with make_client(config) as api:
            await api.income.create("Услуга", "100", operation_time=date(2026, 8, 15))

        assert "2026-08-15T12:00:00" in last_body(route)["operationTime"]

    @respx.mock
    async def test_legal_entity_client(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        async with make_client(config) as api:
            await api.income.create(
                "Разработка",
                "50000",
                client=IncomeClient.legal_entity(name="ООО Ромашка", inn="7707083893"),
                payment_type=PaymentType.ACCOUNT,
            )

        body = last_body(route)
        assert body["paymentType"] == "ACCOUNT"
        assert body["client"]["incomeType"] == "FROM_LEGAL_ENTITY"
        assert body["client"]["inn"] == "7707083893"
        assert body["client"]["displayName"] == "ООО Ромашка"

    @respx.mock
    async def test_float_amount_rejected_before_request(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.post(f"{BASE_URL}/income")
        async with make_client(config) as api:
            with pytest.raises(TypeError, match="float недопустим"):
                await api.income.create("Услуга", 1500.50)  # type: ignore[arg-type]
        assert not route.called

    @respx.mock
    async def test_empty_items_rejected(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        async with make_client(config) as api:
            with pytest.raises(ValueError, match="Список позиций пуст"):
                await api.income.create_multiple([])

    @respx.mock
    async def test_api_rejection_raises(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(400, json={"message": "Превышен лимит дохода"})
        )
        async with make_client(config) as api:
            with pytest.raises(LknpdValidationError, match="Превышен лимит дохода"):
                await api.income.create("Услуга", "100")


class TestIncomeItemValidation:
    def test_empty_name(self) -> None:
        with pytest.raises(ValueError, match="не может быть пустым"):
            IncomeItem("   ", "100")

    def test_zero_amount(self) -> None:
        with pytest.raises(ValueError, match="положительной"):
            IncomeItem("Услуга", "0")

    def test_negative_amount(self) -> None:
        with pytest.raises(ValueError, match="положительной"):
            IncomeItem("Услуга", "-100")

    def test_zero_quantity(self) -> None:
        with pytest.raises(ValueError, match="Количество"):
            IncomeItem("Услуга", "100", 0)

    def test_name_is_trimmed(self) -> None:
        assert IncomeItem("  Услуга  ", "100").name == "Услуга"


class TestCancel:
    @respx.mock
    async def test_cancel(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.post(f"{BASE_URL}/cancel").mock(
            return_value=httpx.Response(
                200,
                json={
                    "incomeInfo": {
                        "approvedReceiptUuid": "uuid-1",
                        "name": "Услуга",
                        "totalAmount": 1500.0,
                        "cancellationInfo": {
                            "operationTime": "2026-08-15T12:00:00Z",
                            "registerTime": "2026-08-15T12:00:01Z",
                            "taxPeriodId": 202501,
                            "comment": "Чек сформирован ошибочно",
                        },
                    }
                },
            )
        )
        async with make_client(config) as api:
            result = await api.income.cancel("uuid-1", CancelComment.MISTAKE)

        assert result.approved_receipt_uuid == "uuid-1"
        assert result.total_amount == Decimal("1500.00")
        assert result.cancellation_info is not None
        assert result.cancellation_info.comment_type is CancelComment.MISTAKE
        assert result.cancellation_info.tax_period_id == 202501

        body = last_body(route)
        assert body["receiptUuid"] == "uuid-1"
        assert body["comment"] == "Чек сформирован ошибочно"
        # ФНС ожидает совпадающие operationTime и requestTime.
        assert body["operationTime"] == body["requestTime"]

    @respx.mock
    async def test_refund_comment(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.post(f"{BASE_URL}/cancel").mock(
            return_value=httpx.Response(200, json={"incomeInfo": {"approvedReceiptUuid": "u"}})
        )
        async with make_client(config) as api:
            await api.income.cancel("u", CancelComment.REFUND)
        assert last_body(route)["comment"] == "Возврат средств"

    @respx.mock
    async def test_unknown_comment_text_does_not_break(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.post(f"{BASE_URL}/cancel").mock(
            return_value=httpx.Response(
                200,
                json={
                    "incomeInfo": {
                        "approvedReceiptUuid": "u",
                        "cancellationInfo": {"comment": "Какой-то новый текст ФНС"},
                    }
                },
            )
        )
        async with make_client(config) as api:
            result = await api.income.cancel("u")
        assert result.cancellation_info is not None
        assert result.cancellation_info.comment == "Какой-то новый текст ФНС"
        assert result.cancellation_info.comment_type is None


class TestIncomeList:
    @staticmethod
    def _page(count: int, *, start: int = 0) -> dict:
        return {
            "content": [
                {
                    "approvedReceiptUuid": f"uuid-{start + i}",
                    "name": "Услуга",
                    "totalAmount": 100.0,
                    "operationTime": "2026-08-15T12:00:00+03:00",
                    "services": [{"name": "Услуга", "amount": 100.0, "quantity": 1}],
                }
                for i in range(count)
            ]
        }

    @respx.mock
    async def test_list_params(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.get(f"{BASE_URL}/incomes").mock(
            return_value=httpx.Response(200, json=self._page(2))
        )
        async with make_client(config) as api:
            page = await api.income.list(
                from_=date(2026, 8, 1),
                to=date(2026, 8, 31),
                limit=10,
                sort_by=SortBy.OPERATION_TIME_ASC,
            )

        assert len(page) == 2
        assert page.content[0].total_amount == Decimal("100.00")

        params = route.calls.last.request.url.params
        assert params["limit"] == "10"
        assert params["sortBy"] == "operation_time:asc"
        assert params["from"].startswith("2026-08-01T00:00:00")
        assert params["to"].startswith("2026-08-31T23:59:59")

    @respx.mock
    async def test_iterate_paginates(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.get(f"{BASE_URL}/incomes").mock(
            side_effect=[
                httpx.Response(200, json=self._page(3, start=0)),
                httpx.Response(200, json=self._page(3, start=3)),
                httpx.Response(200, json=self._page(1, start=6)),
            ]
        )
        async with make_client(config) as api:
            collected = [item async for item in api.income.iterate(page_size=3)]

        assert len(collected) == 7
        assert route.call_count == 3
        assert collected[-1].approved_receipt_uuid == "uuid-6"

    @respx.mock
    async def test_iterate_stops_on_empty_page(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.get(f"{BASE_URL}/incomes").mock(
            side_effect=[
                httpx.Response(200, json=self._page(2, start=0)),
                httpx.Response(200, json={"content": []}),
            ]
        )
        async with make_client(config) as api:
            collected = [item async for item in api.income.iterate(page_size=2)]

        assert len(collected) == 2
        assert route.call_count == 2

    @respx.mock
    async def test_cancelled_flag(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/incomes").mock(
            return_value=httpx.Response(
                200,
                json={
                    "content": [
                        {"approvedReceiptUuid": "a"},
                        {
                            "approvedReceiptUuid": "b",
                            "cancellationInfo": {"comment": "Возврат средств"},
                        },
                    ]
                },
            )
        )
        async with make_client(config) as api:
            page = await api.income.list()

        assert page.content[0].is_cancelled is False
        assert page.content[1].is_cancelled is True

    @respx.mock
    async def test_summary(self, config: ClientConfig, login_route: respx.Route) -> None:
        # Форма ответа снята с живого API; значения синтетические.
        respx.get(f"{BASE_URL}/incomes/summary").mock(
            return_value=httpx.Response(
                200,
                json={
                    "totalAmount": 25000.0,
                    "totalReceipts": 20,
                    "totalCanceledReceipts": 1,
                    "totalCanceledAmount": 1.0,
                    "totalTaxes": 1000.0,
                    "totalCanceledTaxes": 0.5,
                    "usedTaxDeduction": 250.0,
                    "canceledTaxDeduction": 0.1,
                    "totalTaxesToPay": 750.0,
                },
            )
        )
        async with make_client(config) as api:
            summary = await api.income.summary(from_=date(2026, 1, 1), to=date(2026, 12, 31))

        assert summary.total_amount == Decimal("25000.0")
        assert summary.total_receipts == 20
        assert summary.total_canceled_receipts == 1
        assert summary.total_taxes_to_pay == Decimal("750.0")
        assert summary.used_tax_deduction == Decimal("250.0")
        assert summary.active_receipts == 19

    @respx.mock
    async def test_active_receipts_without_data(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/incomes/summary").mock(
            return_value=httpx.Response(200, json={"totalReceipts": 5})
        )
        async with make_client(config) as api:
            summary = await api.income.summary()
        # Отсутствие аннулированных считается нулём, а не ошибкой.
        assert summary.active_receipts == 5


class TestIdempotency:
    @respx.mock
    async def test_guard_required_for_key(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.post(f"{BASE_URL}/income")
        async with make_client(config) as api:
            with pytest.raises(ValueError, match="защита от дублей не настроена"):
                await api.income.create("Услуга", "100", idempotency_key="order-1")
        assert not route.called

    @respx.mock
    async def test_repeat_returns_cached_without_request(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        guard = InMemoryIdempotencyGuard()
        async with make_client(config, guard=guard) as api:
            first = await api.income.create("Услуга", "100", idempotency_key="order-1")
            second = await api.income.create("Услуга", "100", idempotency_key="order-1")

        assert first.approved_receipt_uuid == second.approved_receipt_uuid == "uuid-1"
        assert route.call_count == 1

    @respx.mock
    async def test_reusing_key_with_different_content_is_rejected(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"})
        )
        guard = InMemoryIdempotencyGuard()
        async with make_client(config, guard=guard) as api:
            await api.income.create("Услуга", "100", idempotency_key="order-1")
            with pytest.raises(LknpdValidationError, match="уже использован для другого чека"):
                await api.income.create("Другая услуга", "999", idempotency_key="order-1")

    @respx.mock
    async def test_validation_error_frees_the_key(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """400 означает, что чек не создан — по тому же ключу можно повторить."""
        route = respx.post(f"{BASE_URL}/income").mock(
            side_effect=[
                httpx.Response(400, json={"message": "Некорректная сумма"}),
                httpx.Response(200, json={"approvedReceiptUuid": "uuid-1"}),
            ]
        )
        guard = InMemoryIdempotencyGuard()
        async with make_client(config, guard=guard) as api:
            with pytest.raises(LknpdValidationError):
                await api.income.create("Услуга", "100", idempotency_key="order-1")
            assert guard.get("order-1") is None

            income = await api.income.create("Услуга", "100", idempotency_key="order-1")

        assert income.approved_receipt_uuid == "uuid-1"
        assert route.call_count == 2

    @respx.mock
    async def test_timeout_leaves_pending_then_recovers_existing_receipt(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Обрыв связи: чек мог создаться. Повтор обязан найти его, а не задвоить."""
        create = respx.post(f"{BASE_URL}/income").mock(side_effect=httpx.ReadTimeout("timeout"))
        guard = InMemoryIdempotencyGuard()

        async with make_client(config, guard=guard) as api:
            with pytest.raises(LknpdTransportError):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")

            record = guard.get("order-1")
            assert record is not None
            assert record.status == "pending"

            # Чек в ФНС на самом деле зарегистрировался.
            respx.get(f"{BASE_URL}/incomes").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "content": [
                            {
                                "approvedReceiptUuid": "uuid-recovered",
                                "name": "Консультация",
                                "totalAmount": 1500.0,
                                "services": [
                                    {"name": "Консультация", "amount": 1500.0, "quantity": 1}
                                ],
                            }
                        ]
                    },
                )
            )
            income = await api.income.create("Консультация", "1500", idempotency_key="order-1")

        assert income.approved_receipt_uuid == "uuid-recovered"
        # Второй раз чек не создавался.
        assert create.call_count == 1

    @respx.mock
    async def test_pending_without_match_raises_duplicate_risk(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        create = respx.post(f"{BASE_URL}/income").mock(side_effect=httpx.ReadTimeout("timeout"))
        respx.get(f"{BASE_URL}/incomes").mock(
            return_value=httpx.Response(200, json={"content": []})
        )
        guard = InMemoryIdempotencyGuard()

        async with make_client(config, guard=guard) as api:
            with pytest.raises(LknpdTransportError):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")
            with pytest.raises(LknpdDuplicateRiskError, match="проверьте кабинет"):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")

        assert create.call_count == 1

    @respx.mock
    async def test_cancelled_receipt_is_not_treated_as_recovery(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Аннулированный чек не считается результатом — нужен новый."""
        respx.post(f"{BASE_URL}/income").mock(side_effect=httpx.ReadTimeout("timeout"))
        respx.get(f"{BASE_URL}/incomes").mock(
            return_value=httpx.Response(
                200,
                json={
                    "content": [
                        {
                            "approvedReceiptUuid": "uuid-cancelled",
                            "name": "Консультация",
                            "totalAmount": 1500.0,
                            "cancellationInfo": {"comment": "Чек сформирован ошибочно"},
                        }
                    ]
                },
            )
        )
        guard = InMemoryIdempotencyGuard()
        async with make_client(config, guard=guard) as api:
            with pytest.raises(LknpdTransportError):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")
            with pytest.raises(LknpdDuplicateRiskError):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")

    @respx.mock
    async def test_different_amount_is_not_matched(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.post(f"{BASE_URL}/income").mock(side_effect=httpx.ReadTimeout("timeout"))
        respx.get(f"{BASE_URL}/incomes").mock(
            return_value=httpx.Response(
                200,
                json={
                    "content": [
                        {
                            "approvedReceiptUuid": "uuid-other",
                            "name": "Консультация",
                            "totalAmount": 999.0,
                        }
                    ]
                },
            )
        )
        guard = InMemoryIdempotencyGuard()
        async with make_client(config, guard=guard) as api:
            with pytest.raises(LknpdTransportError):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")
            with pytest.raises(LknpdDuplicateRiskError):
                await api.income.create("Консультация", "1500", idempotency_key="order-1")
