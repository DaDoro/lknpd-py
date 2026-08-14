"""Конфигурация клиента."""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = ["DEFAULT_USER_AGENT", "ClientConfig"]

DEFAULT_BASE_URL = "https://lknpd.nalog.ru/api/v1"

# Веб-кабинет ФНС отправляет UA браузера внутри deviceInfo.metaDetails.
# Значение не влияет на авторизацию, но попадает в журнал устройств кабинета.
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass(slots=True)
class ClientConfig:
    """Настройки транспорта и поведения при сбоях.

    Attributes:
        base_url: Корень API. Меняется только для тестов/прокси.
        connect_timeout: Таймаут установки соединения, сек.
        read_timeout: Таймаут чтения ответа, сек.
        write_timeout: Таймаут отправки тела запроса, сек.
        pool_timeout: Таймаут ожидания свободного соединения в пуле, сек.
        max_retries: Сколько раз повторить запрос при 429/5xx/сетевой ошибке.
            Небезопасные по повтору запросы (создание чека) не ретраятся
            независимо от этого значения — см. `Transport.request`.
        backoff_factor: База экспоненциальной задержки, сек.
        backoff_max: Верхняя граница задержки между попытками, сек.
        token_expiry_leeway: За сколько секунд до истечения считать access-токен
            протухшим. Компенсирует расхождение часов и сетевую задержку.
        app_version: Значение `deviceInfo.appVersion`.
        user_agent: Значение `deviceInfo.metaDetails.userAgent`.
    """

    base_url: str = DEFAULT_BASE_URL
    connect_timeout: float = 10.0
    read_timeout: float = 30.0
    write_timeout: float = 30.0
    pool_timeout: float = 10.0
    max_retries: int = 3
    backoff_factor: float = 0.5
    backoff_max: float = 10.0
    token_expiry_leeway: float = 60.0
    app_version: str = "1.0.0"
    user_agent: str = field(default=DEFAULT_USER_AGENT)
