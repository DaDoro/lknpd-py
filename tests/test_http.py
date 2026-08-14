"""Тесты HTTP-слоя: ретраи, обработка 401, маппинг ошибок."""

from __future__ import annotations

import httpx
import pytest
import respx

from lknpd.config import ClientConfig
from lknpd.exceptions import (
    LknpdForbiddenError,
    LknpdNotFoundError,
    LknpdRateLimitError,
    LknpdResponseError,
    LknpdServerError,
    LknpdTransportError,
    LknpdValidationError,
)
from lknpd.transport.auth import AuthManager
from lknpd.transport.http import Transport, build_http_client
from lknpd.transport.storage import InMemoryTokenStorage
from tests.conftest import BASE_URL, TEST_INN, auth_response


def make_transport(config: ClientConfig) -> Transport:
    client = build_http_client(config)
    auth = AuthManager(
        client,
        inn=TEST_INN,
        password="secret",
        storage=InMemoryTokenStorage(),
        config=config,
    )
    return Transport(client, auth, config=config)


@pytest.fixture
def login_route() -> respx.Route:
    return respx.post(f"{BASE_URL}/auth/lkfl").mock(
        return_value=httpx.Response(200, json=auth_response())
    )


class TestErrorMapping:
    @respx.mock
    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            (400, LknpdValidationError),
            (403, LknpdForbiddenError),
            (404, LknpdNotFoundError),
            (422, LknpdValidationError),
            (429, LknpdRateLimitError),
            (500, LknpdServerError),
            (503, LknpdServerError),
        ],
    )
    async def test_status_maps_to_exception(
        self, config: ClientConfig, login_route: respx.Route, status: int, expected: type
    ) -> None:
        respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(status, json={"message": "ошибка"})
        )
        transport = make_transport(config)
        try:
            with pytest.raises(expected):
                await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()

    @respx.mock
    async def test_error_never_returned_as_data(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Ключевое отличие от референса: 400 не может выглядеть как результат."""
        respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(400, json={"message": "Превышен лимит дохода"})
        )
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdValidationError) as exc_info:
                await transport.post_json("/income", json={}, context="создание чека")
            assert "Превышен лимит дохода" in str(exc_info.value)
            assert exc_info.value.api_message == "Превышен лимит дохода"
        finally:
            await transport.aclose()

    @respx.mock
    async def test_errors_array_shape(self, config: ClientConfig, login_route: respx.Route) -> None:
        respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(
                400, json={"errors": [{"message": "Поле обязательно", "code": "REQUIRED"}]}
            )
        )
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdValidationError) as exc_info:
                await transport.get_json("/user", context="профиль")
            assert exc_info.value.api_code == "REQUIRED"
            assert "Поле обязательно" in str(exc_info.value)
        finally:
            await transport.aclose()

    @respx.mock
    async def test_non_json_error_body(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(502, text="<html>Bad Gateway</html>")
        )
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdServerError):
                await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()

    @respx.mock
    async def test_non_json_success_body(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        respx.get(f"{BASE_URL}/user").mock(return_value=httpx.Response(200, text="не json"))
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdResponseError, match="не является корректным JSON"):
                await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()


class TestRetries:
    @respx.mock
    async def test_server_error_is_retried(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.get(f"{BASE_URL}/user").mock(
            side_effect=[
                httpx.Response(500, json={"message": "сбой"}),
                httpx.Response(500, json={"message": "сбой"}),
                httpx.Response(200, json={"inn": TEST_INN}),
            ]
        )
        transport = make_transport(config)
        try:
            assert await transport.get_json("/user", context="профиль") == {"inn": TEST_INN}
        finally:
            await transport.aclose()
        assert route.call_count == 3

    @respx.mock
    async def test_retries_are_bounded(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(500, json={"message": "сбой"})
        )
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdServerError):
                await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()
        # max_retries=2 -> три попытки суммарно.
        assert route.call_count == 3

    @respx.mock
    async def test_timeout_is_retried(self, config: ClientConfig, login_route: respx.Route) -> None:
        route = respx.get(f"{BASE_URL}/user").mock(
            side_effect=[
                httpx.ReadTimeout("timeout"),
                httpx.Response(200, json={"inn": TEST_INN}),
            ]
        )
        transport = make_transport(config)
        try:
            await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()
        assert route.call_count == 2

    @respx.mock
    async def test_validation_error_is_not_retried(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(400, json={"message": "плохой запрос"})
        )
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdValidationError):
                await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()
        assert route.call_count == 1

    @respx.mock
    async def test_non_retryable_request_runs_once_on_timeout(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        """Создание чека не повторяется — иначе появится дубль."""
        route = respx.post(f"{BASE_URL}/income").mock(side_effect=httpx.ReadTimeout("timeout"))
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdTransportError):
                await transport.post_json(
                    "/income", json={}, context="создание чека", retryable=False
                )
        finally:
            await transport.aclose()
        assert route.call_count == 1

    @respx.mock
    async def test_non_retryable_request_runs_once_on_server_error(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.post(f"{BASE_URL}/income").mock(
            return_value=httpx.Response(500, json={"message": "сбой"})
        )
        transport = make_transport(config)
        try:
            with pytest.raises(LknpdServerError):
                await transport.post_json(
                    "/income", json={}, context="создание чека", retryable=False
                )
        finally:
            await transport.aclose()
        assert route.call_count == 1


class TestUnauthorizedHandling:
    @respx.mock
    async def test_401_triggers_refresh_and_retry(self, config: ClientConfig) -> None:
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response(token="stale"))
        )
        refresh = respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(200, json=auth_response(token="fresh"))
        )
        user = respx.get(f"{BASE_URL}/user").mock(
            side_effect=[
                httpx.Response(401, json={"message": "истёк"}),
                httpx.Response(200, json={"inn": TEST_INN}),
            ]
        )

        transport = make_transport(config)
        try:
            await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()

        assert refresh.called
        assert user.call_count == 2
        assert user.calls[1].request.headers["authorization"] == "Bearer fresh"

    @respx.mock
    async def test_persistent_401_raises(self, config: ClientConfig) -> None:
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response())
        )
        respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(200, json=auth_response(token="fresh"))
        )
        route = respx.get(f"{BASE_URL}/user").mock(
            return_value=httpx.Response(401, json={"message": "нет доступа"})
        )
        transport = make_transport(config)
        try:
            from lknpd.exceptions import LknpdAuthError

            with pytest.raises(LknpdAuthError):
                await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()
        # Один принудительный refresh, дальше ошибка наружу.
        assert route.call_count == 2


class TestRequestShape:
    @respx.mock
    async def test_bearer_header_is_set(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.get(f"{BASE_URL}/user").mock(return_value=httpx.Response(200, json={}))
        transport = make_transport(config)
        try:
            await transport.get_json("/user", context="профиль")
        finally:
            await transport.aclose()
        assert route.calls.last.request.headers["authorization"] == "Bearer access-token-1"

    @respx.mock
    async def test_none_params_are_dropped(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        route = respx.get(f"{BASE_URL}/incomes").mock(return_value=httpx.Response(200, json={}))
        transport = make_transport(config)
        try:
            await transport.get_json(
                "/incomes", params={"limit": 10, "buyerType": None}, context="доходы"
            )
        finally:
            await transport.aclose()
        url = str(route.calls.last.request.url)
        assert "limit=10" in url
        assert "buyerType" not in url

    @respx.mock
    async def test_closed_transport_rejects_requests(
        self, config: ClientConfig, login_route: respx.Route
    ) -> None:
        transport = make_transport(config)
        await transport.aclose()
        with pytest.raises(RuntimeError, match="Клиент закрыт"):
            await transport.get_json("/user", context="профиль")
