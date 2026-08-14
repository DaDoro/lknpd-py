"""Разбор ответов API и превращение ошибок в исключения.

Вынесено отдельно, потому что нужно и авторизации, и основному HTTP-слою,
которые импортируют друг друга в одну сторону.
"""

from __future__ import annotations

from json import JSONDecodeError
from typing import Any

import httpx

from lknpd.exceptions import LknpdResponseError, error_for_status

__all__ = ["parse_json", "raise_for_response"]

#: Заголовки, по которым ФНС отдаёт идентификатор запроса. Полезен в поддержке.
_REQUEST_ID_HEADERS = ("x-request-id", "x-correlation-id", "request-id")


def _extract_request_id(response: httpx.Response) -> str | None:
    for header in _REQUEST_ID_HEADERS:
        if value := response.headers.get(header):
            return str(value)
    return None


def _extract_api_error(response: httpx.Response) -> tuple[str | None, str | None]:
    """Достаёт ``(code, message)`` из тела ошибки.

    ФНС отвечает по-разному: ``{"message": ...}``, ``{"error": ...}`` или
    массивом ``{"errors": [{"message": ...}]}``. Тело может быть и не JSON —
    тогда обе части ``None``.
    """
    try:
        payload = response.json()
    except (JSONDecodeError, ValueError):
        return None, None

    if not isinstance(payload, dict):
        return None, None

    code = payload.get("code") or payload.get("errorCode")
    message = payload.get("message") or payload.get("error") or payload.get("errorMessage")

    if message is None:
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            first = errors[0]
            if isinstance(first, dict):
                message = first.get("message") or first.get("text")
                code = code or first.get("code")
            elif isinstance(first, str):
                message = first

    return (str(code) if code is not None else None, str(message) if message is not None else None)


def raise_for_response(response: httpx.Response, *, context: str) -> None:
    """Поднимает типизированное исключение, если статус неуспешный.

    Args:
        response: Ответ httpx.
        context: Человекочитаемое описание операции для текста ошибки,
            например ``"создание чека"``.
    """
    if not response.is_error:
        return

    api_code, api_message = _extract_api_error(response)
    request_id = _extract_request_id(response)

    # Сообщение ФНС информативнее любого нашего текста ("Неверный логин или
    # пароль", "Указанный Вами ИНН некорректен") — ставим его первым.
    detail = api_message or response.reason_phrase or "неизвестная ошибка"
    raise error_for_status(
        response.status_code,
        message=f"{context}: {detail}",
        api_code=api_code,
        api_message=api_message,
        request_id=request_id,
    )


def parse_json(response: httpx.Response, *, context: str) -> Any:
    """Разбирает успешный ответ как JSON.

    Пустое тело — не ошибка: 204 и 200 без содержимого ФНС отдаёт там, где
    объекта просто нет (например, не выбран основной способ оплаты). В этом
    случае возвращается ``None``.
    """
    if response.status_code == 204 or not response.content.strip():
        return None
    try:
        return response.json()
    except (JSONDecodeError, ValueError) as exc:
        snippet = response.text[:200]
        raise LknpdResponseError(
            f"{context}: ответ не является корректным JSON ({snippet!r})",
            status_code=response.status_code,
            request_id=_extract_request_id(response),
        ) from exc
