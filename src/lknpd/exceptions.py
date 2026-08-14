"""Иерархия исключений клиента.

Правило: любой неуспешный ответ ФНС превращается в исключение. Клиент никогда
не возвращает «сырой» словарь с ошибкой вместо результата.
"""

from __future__ import annotations

__all__ = [
    "LknpdAuthError",
    "LknpdDuplicateRiskError",
    "LknpdError",
    "LknpdForbiddenError",
    "LknpdNotFoundError",
    "LknpdRateLimitError",
    "LknpdResponseError",
    "LknpdServerError",
    "LknpdTransportError",
    "LknpdValidationError",
    "error_for_status",
]


class LknpdError(Exception):
    """Базовая ошибка клиента."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        api_code: str | None = None,
        api_message: str | None = None,
        request_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.api_code = api_code
        self.api_message = api_message
        self.request_id = request_id

    def __str__(self) -> str:
        parts = [self.message]
        if self.status_code is not None:
            parts.append(f"HTTP {self.status_code}")
        if self.api_code:
            parts.append(f"code={self.api_code}")
        if self.request_id:
            parts.append(f"request_id={self.request_id}")
        return " | ".join(parts)


class LknpdAuthError(LknpdError):
    """Не удалось авторизоваться или обновить токен (401, неверный ИНН/пароль)."""


class LknpdValidationError(LknpdError):
    """ФНС отклонила запрос по содержанию (400/422)."""


class LknpdForbiddenError(LknpdError):
    """Доступ запрещён (403)."""


class LknpdNotFoundError(LknpdError):
    """Объект не найден (404)."""


class LknpdRateLimitError(LknpdError):
    """Слишком много запросов (429)."""


class LknpdServerError(LknpdError):
    """Ошибка на стороне ФНС (5xx)."""


class LknpdTransportError(LknpdError):
    """Сетевая ошибка или таймаут — ответ не получен."""


class LknpdResponseError(LknpdError):
    """Ответ получен, но не разобрался в ожидаемую модель."""


class LknpdDuplicateRiskError(LknpdError):
    """Повторная отправка чека небезопасна: предыдущая попытка не завершилась однозначно.

    Поднимается защитой от дублей, когда по журналу видно незавершённую операцию,
    но найти соответствующий чек в ФНС не удалось. Требует ручного разбора —
    автоматический повтор мог бы создать второй чек на ту же услугу.
    """


_STATUS_MAP: dict[int, type[LknpdError]] = {
    400: LknpdValidationError,
    401: LknpdAuthError,
    403: LknpdForbiddenError,
    404: LknpdNotFoundError,
    422: LknpdValidationError,
    429: LknpdRateLimitError,
}


def error_for_status(
    status_code: int,
    *,
    message: str,
    api_code: str | None = None,
    api_message: str | None = None,
    request_id: str | None = None,
) -> LknpdError:
    """Подбирает класс исключения по HTTP-статусу."""
    if status_code >= 500:
        exc_type: type[LknpdError] = LknpdServerError
    else:
        exc_type = _STATUS_MAP.get(status_code, LknpdError)
    return exc_type(
        message,
        status_code=status_code,
        api_code=api_code,
        api_message=api_message,
        request_id=request_id,
    )
