"""HTTP-слой: подстановка токена, ретраи, разбор ошибок.

Ключевое отличие от референсного клиента — статус проверяется всегда. Ответ
``400 {"message": "..."}`` не может быть перепутан с успешно созданным чеком.

Про ретраи: повтор безопасен только для запросов, которые не меняют состояние
или идемпотентны. ``POST /income`` таковым **не** является — повтор по таймауту
создаёт второй чек на ту же услугу. Поэтому небезопасные запросы помечаются
``retryable=False`` и выполняются ровно один раз.
"""

from __future__ import annotations

import asyncio
import logging
import random
from typing import Any

import httpx

from lknpd.config import ClientConfig
from lknpd.exceptions import LknpdRateLimitError, LknpdServerError, LknpdTransportError
from lknpd.transport._response import parse_json, raise_for_response
from lknpd.transport.auth import AuthManager

__all__ = ["Transport", "build_http_client"]

logger = logging.getLogger("lknpd.http")

_BASE_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
    "content-type": "application/json",
    "referrer": "https://lknpd.nalog.ru/",
}


def build_http_client(config: ClientConfig) -> httpx.AsyncClient:
    """Создаёт настроенный ``httpx.AsyncClient``."""
    return httpx.AsyncClient(
        base_url=config.base_url,
        headers=dict(_BASE_HEADERS),
        timeout=httpx.Timeout(
            connect=config.connect_timeout,
            read=config.read_timeout,
            write=config.write_timeout,
            pool=config.pool_timeout,
        ),
    )


class Transport:
    """Выполняет авторизованные запросы к API."""

    def __init__(
        self,
        http_client: httpx.AsyncClient,
        auth: AuthManager,
        *,
        config: ClientConfig | None = None,
        owns_client: bool = True,
    ) -> None:
        self._http = http_client
        self._auth = auth
        self._config = config or ClientConfig()
        self._owns_client = owns_client
        self._closed = False

    @property
    def auth(self) -> AuthManager:
        return self._auth

    @property
    def config(self) -> ClientConfig:
        return self._config

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        context: str,
        retryable: bool = True,
    ) -> httpx.Response:
        """Выполняет запрос с авторизацией, повторами и разбором ошибок.

        Args:
            method: HTTP-метод.
            path: Путь относительно ``base_url``.
            json: Тело запроса.
            params: Query-параметры. ``None``-значения отбрасываются.
            context: Описание операции для сообщений об ошибках.
            retryable: Можно ли безопасно повторить запрос. Для создания
                чеков и счетов — всегда ``False``.

        Returns:
            Успешный ответ httpx.

        Raises:
            LknpdError: Любая ошибка API или транспорта.
        """
        if self._closed:
            raise RuntimeError("Клиент закрыт — создайте новый экземпляр LknpdClient")

        clean_params = _clean_params(params)
        attempts = self._config.max_retries + 1 if retryable else 1
        refreshed = False
        last_error: Exception | None = None

        for attempt in range(1, attempts + 1):
            token = await self._auth.get_access_token()
            try:
                response = await self._http.request(
                    method,
                    path,
                    json=json,
                    params=clean_params,
                    headers={"authorization": f"Bearer {token}"},
                )
            except httpx.TimeoutException as exc:
                last_error = LknpdTransportError(f"{context}: истёк таймаут запроса")
                logger.warning("%s: таймаут (попытка %d/%d)", context, attempt, attempts)
                if attempt < attempts:
                    await self._sleep_backoff(attempt)
                    continue
                raise last_error from exc
            except httpx.HTTPError as exc:
                last_error = LknpdTransportError(f"{context}: сетевая ошибка ({exc})")
                logger.warning(
                    "%s: сетевая ошибка %s (попытка %d/%d)", context, exc, attempt, attempts
                )
                if attempt < attempts:
                    await self._sleep_backoff(attempt)
                    continue
                raise last_error from exc

            # 401 на «живом» по времени токене: часы разошлись или сессию
            # отозвали. Один принудительный refresh, затем повтор.
            if response.status_code == 401 and not refreshed:
                refreshed = True
                logger.info("%s: получен 401, принудительно обновляем токен", context)
                await self._auth.get_access_token(force_refresh=True)
                continue

            try:
                raise_for_response(response, context=context)
            except (LknpdRateLimitError, LknpdServerError) as exc:
                last_error = exc
                if attempt < attempts:
                    delay = _retry_after(response) or self._backoff_delay(attempt)
                    logger.warning(
                        "%s: %s, повтор через %.1f с (попытка %d/%d)",
                        context,
                        exc.status_code,
                        delay,
                        attempt,
                        attempts,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise

            return response

        # Единственный путь сюда — исчерпание попыток после 401-обновления.
        raise last_error or LknpdTransportError(f"{context}: запрос не выполнен")

    async def get_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        context: str,
    ) -> Any:
        response = await self.request("GET", path, params=params, context=context)
        return parse_json(response, context=context)

    async def post_json(
        self,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        context: str,
        retryable: bool = True,
    ) -> Any:
        response = await self.request(
            "POST", path, json=json, params=params, context=context, retryable=retryable
        )
        return parse_json(response, context=context)

    async def get_bytes(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        context: str,
    ) -> bytes:
        response = await self.request("GET", path, params=params, context=context)
        return response.content

    def _backoff_delay(self, attempt: int) -> float:
        """Экспоненциальная задержка с джиттером.

        Джиттер разводит одновременно стартовавшие клиенты, иначе они повторяют
        запросы синхронно и снова упираются в лимит.
        """
        raw: float = self._config.backoff_factor * (2 ** (attempt - 1))
        capped = min(raw, self._config.backoff_max)
        return capped * (0.5 + random.random() / 2)

    async def _sleep_backoff(self, attempt: int) -> None:
        await asyncio.sleep(self._backoff_delay(attempt))

    async def aclose(self) -> None:
        """Закрывает HTTP-клиент, если он принадлежит транспорту."""
        self._closed = True
        if self._owns_client:
            await self._http.aclose()


def _clean_params(params: dict[str, Any] | None) -> dict[str, Any] | None:
    """Убирает ``None`` — httpx иначе отправил бы их строкой ``"None"``."""
    if not params:
        return None
    cleaned = {key: value for key, value in params.items() if value is not None}
    return cleaned or None


def _retry_after(response: httpx.Response) -> float | None:
    """Читает заголовок ``Retry-After`` в секундах, если он есть."""
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        # Форма с HTTP-датой встречается редко; игнорируем в пользу backoff.
        return None
