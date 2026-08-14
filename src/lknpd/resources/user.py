"""Профиль пользователя."""

from __future__ import annotations

from lknpd.models.user import User
from lknpd.resources.base import BaseResource

__all__ = ["UserResource"]


class UserResource(BaseResource):
    """Раздел «Профиль»."""

    async def get(self) -> User:
        """Возвращает данные текущего пользователя — ``GET /user``."""
        data = await self._transport.get_json("/user", context="профиль пользователя")
        return self._parse(User, data, context="профиль пользователя")
