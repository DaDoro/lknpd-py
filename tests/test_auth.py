"""Тесты авторизации и обновления токена."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from lknpd.config import ClientConfig
from lknpd.exceptions import LknpdAuthError
from lknpd.transport.auth import AuthManager
from lknpd.transport.http import build_http_client
from lknpd.transport.storage import InMemoryTokenStorage, SessionState
from tests.conftest import BASE_URL, TEST_INN, auth_response


def make_auth(
    config: ClientConfig,
    *,
    password: str | None = "secret",
    refresh_token: str | None = None,
    storage: InMemoryTokenStorage | None = None,
) -> tuple[AuthManager, httpx.AsyncClient]:
    client = build_http_client(config)
    auth = AuthManager(
        client,
        inn=TEST_INN if password else None,
        password=password,
        refresh_token=refresh_token,
        storage=storage or InMemoryTokenStorage(),
        config=config,
    )
    return auth, client


class TestPasswordLogin:
    @respx.mock
    async def test_successful_login(self, config: ClientConfig) -> None:
        route = respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response())
        )
        auth, client = make_auth(config)
        async with client:
            assert await auth.get_access_token() == "access-token-1"

        assert route.called
        assert auth.inn == TEST_INN
        assert auth.refresh_token == "refresh-token-1"

    @respx.mock
    async def test_request_body_shape(self, config: ClientConfig) -> None:
        route = respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response())
        )
        auth, client = make_auth(config)
        async with client:
            await auth.get_access_token()

        body = route.calls.last.request.read().decode()
        import json

        payload = json.loads(body)
        assert payload["username"] == TEST_INN
        assert payload["password"] == "secret"
        device = payload["deviceInfo"]
        assert device["sourceType"] == "WEB"
        assert len(device["sourceDeviceId"]) == 21
        assert "userAgent" in device["metaDetails"]

    @respx.mock
    async def test_wrong_credentials_message_is_surfaced(self, config: ClientConfig) -> None:
        """Сообщение ФНС должно доходить до пользователя без искажений."""
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(401, json={"message": "Неверный логин или пароль"})
        )
        auth, client = make_auth(config)
        async with client:
            with pytest.raises(LknpdAuthError) as exc_info:
                await auth.get_access_token()

        assert "Неверный логин или пароль" in str(exc_info.value)
        assert exc_info.value.status_code == 401

    @respx.mock
    async def test_non_auth_status_still_becomes_auth_error(self, config: ClientConfig) -> None:
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(400, json={"message": "Указанный Вами ИНН некорректен"})
        )
        auth, client = make_auth(config)
        async with client:
            with pytest.raises(LknpdAuthError, match="ИНН некорректен"):
                await auth.get_access_token()

    @respx.mock
    async def test_missing_token_field(self, config: ClientConfig) -> None:
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json={"profile": {"inn": TEST_INN}})
        )
        auth, client = make_auth(config)
        async with client:
            with pytest.raises(LknpdAuthError, match="отсутствует поле 'token'"):
                await auth.get_access_token()

    @respx.mock
    async def test_timeout_becomes_transport_error(self, config: ClientConfig) -> None:
        from lknpd.exceptions import LknpdTransportError

        respx.post(f"{BASE_URL}/auth/lkfl").mock(side_effect=httpx.ConnectTimeout("timeout"))
        auth, client = make_auth(config)
        async with client:
            with pytest.raises(LknpdTransportError):
                await auth.get_access_token()


class TestRefresh:
    @respx.mock
    async def test_refresh_used_when_access_expired(self, config: ClientConfig) -> None:
        """Именно этот путь в референсном клиенте падал с TypeError."""
        storage = InMemoryTokenStorage(
            SessionState(
                device_id="a" * 21,
                refresh_token="stored-refresh",
                access_token="expired",
                expires_at=datetime.now(UTC) - timedelta(minutes=5),
                inn=TEST_INN,
            )
        )
        route = respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(200, json=auth_response(token="access-token-2"))
        )
        login = respx.post(f"{BASE_URL}/auth/lkfl")

        auth, client = make_auth(config, storage=storage)
        async with client:
            assert await auth.get_access_token() == "access-token-2"

        assert route.called
        assert not login.called

    @respx.mock
    async def test_refresh_keeps_old_token_when_not_returned(self, config: ClientConfig) -> None:
        storage = InMemoryTokenStorage(
            SessionState(
                device_id="a" * 21,
                refresh_token="stored-refresh",
                expires_at=datetime.now(UTC) - timedelta(minutes=5),
                inn=TEST_INN,
            )
        )
        respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(200, json=auth_response(token="new", refresh=None))
        )
        auth, client = make_auth(config, storage=storage)
        async with client:
            await auth.get_access_token()
        assert auth.refresh_token == "stored-refresh"

    @respx.mock
    async def test_rejected_refresh_falls_back_to_password(self, config: ClientConfig) -> None:
        storage = InMemoryTokenStorage(
            SessionState(device_id="a" * 21, refresh_token="revoked", inn=TEST_INN)
        )
        refresh = respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(401, json={"message": "Токен отозван"})
        )
        login = respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response(token="fresh"))
        )

        auth, client = make_auth(config, storage=storage)
        async with client:
            assert await auth.get_access_token() == "fresh"

        assert refresh.called
        assert login.called

    @respx.mock
    async def test_rejected_refresh_without_password_raises(self, config: ClientConfig) -> None:
        respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(401, json={"message": "Токен отозван"})
        )
        auth, client = make_auth(config, password=None, refresh_token="revoked")
        async with client:
            with pytest.raises(LknpdAuthError, match="Токен отозван"):
                await auth.get_access_token()

    @respx.mock
    async def test_valid_token_is_reused(self, config: ClientConfig) -> None:
        route = respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response())
        )
        auth, client = make_auth(config)
        async with client:
            await auth.get_access_token()
            await auth.get_access_token()
            await auth.get_access_token()
        assert route.call_count == 1

    @respx.mock
    async def test_force_refresh_bypasses_cache(self, config: ClientConfig) -> None:
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response())
        )
        refresh = respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(200, json=auth_response(token="forced"))
        )
        auth, client = make_auth(config)
        async with client:
            await auth.get_access_token()
            assert await auth.get_access_token(force_refresh=True) == "forced"
        assert refresh.called


class TestConcurrency:
    @respx.mock
    async def test_parallel_calls_login_once(self, config: ClientConfig) -> None:
        """Двадцать параллельных запросов не должны логиниться двадцать раз."""

        async def slow_login(request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(0.05)
            return httpx.Response(200, json=auth_response())

        route = respx.post(f"{BASE_URL}/auth/lkfl").mock(side_effect=slow_login)

        auth, client = make_auth(config)
        async with client:
            tokens = await asyncio.gather(*(auth.get_access_token() for _ in range(20)))

        assert route.call_count == 1
        assert set(tokens) == {"access-token-1"}


class TestExpiryLeeway:
    @respx.mock
    async def test_token_expiring_within_leeway_is_refreshed(self) -> None:
        """Токен, живущий меньше запаса, считается протухшим заранее."""
        config = ClientConfig(token_expiry_leeway=120.0)
        storage = InMemoryTokenStorage(
            SessionState(
                device_id="a" * 21,
                refresh_token="stored",
                access_token="almost-expired",
                # Ещё не истёк, но до конца меньше, чем запас в 120 секунд.
                expires_at=datetime.now(UTC) + timedelta(seconds=30),
                inn=TEST_INN,
            )
        )
        route = respx.post(f"{BASE_URL}/auth/token").mock(
            return_value=httpx.Response(200, json=auth_response(token="renewed"))
        )
        auth, client = make_auth(config, storage=storage)
        async with client:
            assert await auth.get_access_token() == "renewed"
        assert route.called


class TestDeviceIdPersistence:
    @respx.mock
    async def test_device_id_survives_new_manager(self, config: ClientConfig) -> None:
        """Между запусками ФНС должна видеть то же устройство."""
        respx.post(f"{BASE_URL}/auth/lkfl").mock(
            return_value=httpx.Response(200, json=auth_response())
        )
        storage = InMemoryTokenStorage()

        auth1, client1 = make_auth(config, storage=storage)
        async with client1:
            await auth1.get_access_token()
        first_device = auth1.device.source_device_id

        auth2, client2 = make_auth(config, storage=storage)
        async with client2:
            await auth2.get_access_token()

        assert auth2.device.source_device_id == first_device


class TestValidation:
    def test_requires_password_or_refresh(self, config: ClientConfig) -> None:
        client = build_http_client(config)
        with pytest.raises(ValueError, match="пароль, либо refresh_token"):
            AuthManager(client, inn=TEST_INN, config=config)

    def test_password_requires_inn(self, config: ClientConfig) -> None:
        client = build_http_client(config)
        with pytest.raises(ValueError, match="обязателен ИНН"):
            AuthManager(client, password="secret", config=config)
