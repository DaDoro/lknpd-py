"""Авторизация по ИНН и паролю с автоматическим обновлением токена.

Схема ФНС:

* ``POST /auth/lkfl`` — ИНН и пароль в обмен на пару access/refresh токенов.
  Access живёт несколько часов, refresh — бессрочно.
* ``POST /auth/token`` — refresh в обмен на новый access.

Пароль от личного кабинета ФНС, а не от Госуслуг. При входе через ЕСИА пароль
нужно предварительно задать на lkfl2.nalog.ru.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from lknpd.config import ClientConfig
from lknpd.exceptions import LknpdAuthError, LknpdError, LknpdTransportError
from lknpd.transport._response import parse_json, raise_for_response
from lknpd.transport.device import DeviceInfo
from lknpd.transport.storage import InMemoryTokenStorage, SessionState, TokenStorage
from lknpd.utils.dt import parse_api_datetime

__all__ = ["AuthManager"]

logger = logging.getLogger("lknpd.auth")

_LKFL_PATH = "/auth/lkfl"
_REFRESH_PATH = "/auth/token"


class AuthManager:
    """Держит токены и следит за их актуальностью.

    Все обновления сериализованы через :class:`asyncio.Lock`: при десятке
    параллельных запросов с протухшим токеном логин выполняется один раз,
    а не десять.
    """

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        *,
        inn: str | None = None,
        password: str | None = None,
        refresh_token: str | None = None,
        storage: TokenStorage | None = None,
        config: ClientConfig | None = None,
    ) -> None:
        if not (password or refresh_token):
            raise ValueError("Нужен либо пароль, либо refresh_token")
        if password and not inn:
            raise ValueError("Для входа по паролю обязателен ИНН")

        self._http = http_client
        self._config = config or ClientConfig()
        self._storage: TokenStorage = storage or InMemoryTokenStorage()
        self.__password = password
        self._lock = asyncio.Lock()

        state = self._storage.load()
        if state is None:
            state = SessionState(
                device_id=DeviceInfo.create(
                    app_version=self._config.app_version,
                    user_agent=self._config.user_agent,
                ).source_device_id
            )
        # Явно переданный refresh_token важнее сохранённого.
        if refresh_token:
            state.refresh_token = refresh_token
            state.access_token = None
            state.expires_at = None
        if inn:
            state.inn = state.inn or inn

        self._state = state
        self._login = inn

    @property
    def device(self) -> DeviceInfo:
        """Описание устройства с постоянным ``device_id``."""
        return DeviceInfo(
            source_device_id=self._state.device_id,
            app_version=self._config.app_version,
            user_agent=self._config.user_agent,
        )

    @property
    def inn(self) -> str | None:
        """ИНН из профиля. Доступен после первой успешной авторизации."""
        return self._state.inn

    @property
    def refresh_token(self) -> str | None:
        """Текущий refresh-токен — можно сохранить, чтобы не хранить пароль."""
        return self._state.refresh_token

    @property
    def is_access_token_valid(self) -> bool:
        """Есть ли непротухший access-токен с учётом запаса времени."""
        if not self._state.access_token or self._state.expires_at is None:
            return False
        deadline = datetime.now(UTC) + timedelta(seconds=self._config.token_expiry_leeway)
        return self._state.expires_at > deadline

    async def get_access_token(self, *, force_refresh: bool = False) -> str:
        """Возвращает действующий access-токен, обновляя его при необходимости.

        Args:
            force_refresh: Обновить принудительно. Используется, когда ФНС
                ответила 401 на токен, который по времени ещё считался живым.
        """
        if not force_refresh and self.is_access_token_valid:
            assert self._state.access_token is not None
            return self._state.access_token

        async with self._lock:
            # Пока ждали блокировку, другая корутина могла всё обновить.
            if not force_refresh and self.is_access_token_valid:
                assert self._state.access_token is not None
                return self._state.access_token

            await self._authenticate()
            assert self._state.access_token is not None
            return self._state.access_token

    async def _authenticate(self) -> None:
        """Обновляет токен: сначала по refresh, при неудаче — по паролю."""
        if self._state.refresh_token:
            try:
                await self._refresh()
                return
            except LknpdAuthError:
                if not self.__password:
                    raise
                # Refresh отозван (смена пароля, выход из всех устройств) —
                # пробуем полный вход, если пароль у нас есть.
                logger.info("refresh-токен отклонён, выполняется вход по паролю")
                self._state.refresh_token = None

        if not self.__password:
            raise LknpdAuthError(
                "Нет действующего refresh-токена и не задан пароль для повторного входа"
            )
        await self._login_with_password()

    async def _login_with_password(self) -> None:
        assert self._login is not None
        payload = {
            "username": self._login,
            "password": self.__password,
            "deviceInfo": self.device.to_payload(),
        }
        data = await self._post(_LKFL_PATH, payload, context="авторизация по ИНН и паролю")
        self._apply_tokens(data)
        profile = data.get("profile")
        if isinstance(profile, dict) and profile.get("inn"):
            self._state.inn = str(profile["inn"])
        self._persist()
        logger.debug("вход по паролю выполнен, инн=%s", self._state.inn)

    async def _refresh(self) -> None:
        payload = {
            "refreshToken": self._state.refresh_token,
            "deviceInfo": self.device.to_payload(),
        }
        data = await self._post(_REFRESH_PATH, payload, context="обновление токена")
        self._apply_tokens(data)
        if not self._state.inn:
            profile = data.get("profile")
            if isinstance(profile, dict) and profile.get("inn"):
                self._state.inn = str(profile["inn"])
        self._persist()
        logger.debug("access-токен обновлён")

    def _apply_tokens(self, data: dict[str, Any]) -> None:
        token = data.get("token")
        if not token:
            raise LknpdAuthError("В ответе ФНС отсутствует поле 'token'")
        self._state.access_token = str(token)

        # ФНС возвращает новый refresh не всегда — старый остаётся валидным.
        if refresh := data.get("refreshToken"):
            self._state.refresh_token = str(refresh)

        expires_at = parse_api_datetime(data.get("tokenExpireIn"))
        if expires_at is None:
            # Без срока годности считаем токен живущим час: при 401 сработает
            # принудительное обновление, так что риск ограничен.
            expires_at = datetime.now(UTC) + timedelta(hours=1)
        elif expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        self._state.expires_at = expires_at

    def _persist(self) -> None:
        try:
            self._storage.save(self._state)
        except OSError as exc:
            # Сессия в памяти рабочая — неудачная запись на диск не должна
            # ронять уже успешную авторизацию.
            logger.warning("не удалось сохранить состояние сессии: %s", exc)

    async def _post(self, path: str, payload: dict[str, Any], *, context: str) -> dict[str, Any]:
        try:
            response = await self._http.post(path, json=payload)
        except httpx.TimeoutException as exc:
            raise LknpdTransportError(f"{context}: истёк таймаут запроса") from exc
        except httpx.HTTPError as exc:
            raise LknpdTransportError(f"{context}: сетевая ошибка ({exc})") from exc

        try:
            raise_for_response(response, context=context)
        except LknpdError as exc:
            # Любая ошибка на эндпоинтах авторизации — ошибка авторизации,
            # чтобы вызывающему не приходилось разбирать статусы вручную.
            if isinstance(exc, LknpdAuthError):
                raise
            raise LknpdAuthError(
                exc.message,
                status_code=exc.status_code,
                api_code=exc.api_code,
                api_message=exc.api_message,
                request_id=exc.request_id,
            ) from exc

        data = parse_json(response, context=context)
        if not isinstance(data, dict):
            raise LknpdAuthError(f"{context}: ожидался объект JSON, получен {type(data).__name__}")
        return data

    def logout(self) -> None:
        """Забывает токены и удаляет сохранённое состояние."""
        self._state.access_token = None
        self._state.refresh_token = None
        self._state.expires_at = None
        self._storage.clear()

    def __repr__(self) -> str:
        return f"AuthManager(inn={self._state.inn!r}, device_id={self._state.device_id!r})"
