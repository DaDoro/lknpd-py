"""Идентификация устройства.

Каждый запрос к API сопровождается блоком ``deviceInfo``. Кабинет ФНС ведёт
журнал устройств по ``sourceDeviceId``, поэтому идентификатор должен быть
постоянным между запусками — иначе каждая сессия выглядит как вход с нового
устройства. Постоянство обеспечивает :mod:`lknpd.transport.storage`.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Any

from lknpd.config import DEFAULT_USER_AGENT

__all__ = ["DEVICE_ID_ALPHABET", "DEVICE_ID_LENGTH", "DeviceInfo", "generate_device_id"]

#: Веб-кабинет ФНС генерирует идентификатор из строчных букв и цифр.
DEVICE_ID_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"

#: Длина идентификатора в веб-клиенте ФНС.
DEVICE_ID_LENGTH = 21


def generate_device_id() -> str:
    """Создаёт новый идентификатор устройства.

    Используется ``secrets``, а не ``random``: идентификатор косвенно участвует
    в привязке сессии, и предсказуемый ГПСЧ здесь неуместен.
    """
    return "".join(secrets.choice(DEVICE_ID_ALPHABET) for _ in range(DEVICE_ID_LENGTH))


@dataclass(frozen=True, slots=True)
class DeviceInfo:
    """Блок ``deviceInfo``, который ФНС ждёт в теле запросов авторизации."""

    source_device_id: str
    source_type: str = "WEB"
    app_version: str = "1.0.0"
    user_agent: str = DEFAULT_USER_AGENT

    @classmethod
    def create(
        cls,
        *,
        device_id: str | None = None,
        app_version: str = "1.0.0",
        user_agent: str = DEFAULT_USER_AGENT,
    ) -> DeviceInfo:
        """Собирает описание устройства, генерируя ``device_id`` при отсутствии."""
        return cls(
            source_device_id=device_id or generate_device_id(),
            app_version=app_version,
            user_agent=user_agent,
        )

    def to_payload(self) -> dict[str, Any]:
        """Представление для тела запроса."""
        return {
            "sourceDeviceId": self.source_device_id,
            "sourceType": self.source_type,
            "appVersion": self.app_version,
            "metaDetails": {"userAgent": self.user_agent},
        }
