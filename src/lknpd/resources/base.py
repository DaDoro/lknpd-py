"""Общая основа ресурсов."""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import ValidationError

from lknpd.exceptions import LknpdResponseError
from lknpd.models.base import LknpdModel
from lknpd.transport.http import Transport

__all__ = ["BaseResource"]

ModelT = TypeVar("ModelT", bound=LknpdModel)


class BaseResource:
    """Базовый класс ресурса — держит транспорт и разбирает ответы в модели."""

    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    @property
    def _auth(self) -> Any:
        return self._transport.auth

    async def _require_inn(self) -> str:
        """Возвращает ИНН пользователя, при необходимости выполняя вход.

        ИНН нужен для путей вида ``/receipt/{inn}/...``, а появляется он только
        из профиля после авторизации.
        """
        if inn := self._transport.auth.inn:
            return inn
        await self._transport.auth.get_access_token()
        inn = self._transport.auth.inn
        if not inn:
            raise LknpdResponseError("ФНС не вернула ИНН в профиле — путь запроса не построить")
        return inn

    @staticmethod
    def _parse(model: type[ModelT], data: Any, *, context: str) -> ModelT:
        """Валидирует ответ в модель, превращая ошибку разбора в LknpdResponseError."""
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise LknpdResponseError(
                f"{context}: не удалось разобрать ответ ФНС в {model.__name__} ({exc})"
            ) from exc
