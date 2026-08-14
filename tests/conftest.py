"""Общие фикстуры тестов."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lknpd.config import ClientConfig

BASE_URL = "https://lknpd.nalog.ru/api/v1"
TEST_INN = "123456789012"


@pytest.fixture
def config() -> ClientConfig:
    """Конфигурация без задержек — тесты не должны ждать backoff."""
    return ClientConfig(backoff_factor=0.0, backoff_max=0.0, max_retries=2)


def auth_response(
    *,
    token: str = "access-token-1",
    refresh: str | None = "refresh-token-1",
    expires_in_hours: float = 4,
    inn: str = TEST_INN,
) -> dict[str, Any]:
    """Ответ ФНС на авторизацию или обновление токена."""
    expires_at = datetime.now(UTC) + timedelta(hours=expires_in_hours)
    payload: dict[str, Any] = {
        "token": token,
        "tokenExpireIn": expires_at.isoformat().replace("+00:00", "Z"),
        "profile": {"inn": inn, "displayName": "Иванов Иван"},
    }
    if refresh is not None:
        payload["refreshToken"] = refresh
    return payload
