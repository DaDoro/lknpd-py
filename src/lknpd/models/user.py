"""Профиль самозанятого — ``GET /user``."""

from __future__ import annotations

from lknpd.models.base import ApiDateTime, LknpdModel

__all__ = ["User"]


class User(LknpdModel):
    """Данные текущего пользователя личного кабинета."""

    id: int | None = None
    inn: str | None = None
    snils: str | None = None
    login: str | None = None
    display_name: str | None = None
    last_name: str | None = None
    first_name: str | None = None
    middle_name: str | None = None
    email: str | None = None
    phone: str | None = None
    status: str | None = None
    avatar_exists: bool | None = None
    restricted_mode: bool | None = None
    hide_cancelled_receipt: bool | None = None
    register_available: str | None = None
    registration_date: ApiDateTime | None = None
    initial_registration_date: ApiDateTime | None = None
    first_receipt_register_time: ApiDateTime | None = None
    first_receipt_cancel_time: ApiDateTime | None = None
    pfr_url: str | None = None

    def __repr__(self) -> str:
        """Скрывает СНИЛС и контакты — профиль часто печатают при отладке."""
        return f"User(inn={self.inn!r}, display_name={self.display_name!r}, status={self.status!r})"
