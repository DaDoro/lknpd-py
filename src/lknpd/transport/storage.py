"""Хранилище сессии: device_id и токены.

Сохранять состояние между запусками нужно по двум причинам:

* ``device_id`` остаётся тем же — кабинет ФНС не видит новое устройство при
  каждом запуске скрипта;
* ``refreshToken`` не истекает, поэтому повторная авторизация по паролю не
  требуется, и пароль можно вообще не хранить на сервере.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from lknpd.utils.dt import parse_api_datetime

__all__ = [
    "InMemoryTokenStorage",
    "JsonFileTokenStorage",
    "SessionState",
    "TokenStorage",
]


@dataclass(slots=True)
class SessionState:
    """Сохраняемое состояние авторизованной сессии."""

    device_id: str
    refresh_token: str | None = None
    access_token: str | None = None
    expires_at: datetime | None = None
    inn: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        if self.expires_at is not None:
            data["expires_at"] = self.expires_at.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SessionState:
        return cls(
            device_id=data["device_id"],
            refresh_token=data.get("refresh_token"),
            access_token=data.get("access_token"),
            expires_at=parse_api_datetime(data.get("expires_at")),
            inn=data.get("inn"),
        )

    def __repr__(self) -> str:
        """Маскирует токены — состояние часто попадает в логи и трейсбеки."""
        return (
            f"SessionState(device_id={self.device_id!r}, "
            f"refresh_token={_mask(self.refresh_token)}, "
            f"access_token={_mask(self.access_token)}, "
            f"expires_at={self.expires_at!r}, inn={self.inn!r})"
        )


def _mask(value: str | None) -> str:
    """Показывает только хвост секрета — достаточно, чтобы отличить токены."""
    if not value:
        return "None"
    return f"'...{value[-4:]}'" if len(value) > 4 else "'***'"


@runtime_checkable
class TokenStorage(Protocol):
    """Интерфейс хранилища сессии.

    Реализация может держать состояние в файле, БД, Redis или секрет-менеджере.
    """

    def load(self) -> SessionState | None:
        """Возвращает сохранённое состояние или ``None``, если его нет."""
        ...

    def save(self, state: SessionState) -> None:
        """Сохраняет состояние, перезаписывая предыдущее."""
        ...

    def clear(self) -> None:
        """Удаляет сохранённое состояние."""
        ...


class InMemoryTokenStorage:
    """Хранилище в памяти процесса — поведение по умолчанию.

    Состояние теряется при перезапуске: каждый запуск заново логинится по
    паролю и получает новый ``device_id``. Для служб и cron лучше
    :class:`JsonFileTokenStorage`.
    """

    def __init__(self, state: SessionState | None = None) -> None:
        self._state = state

    def load(self) -> SessionState | None:
        return self._state

    def save(self, state: SessionState) -> None:
        self._state = state

    def clear(self) -> None:
        self._state = None


class JsonFileTokenStorage:
    """Хранилище в JSON-файле с правами ``0600``.

    Запись атомарная — через временный файл в том же каталоге и ``os.replace``.
    Прерывание процесса на середине записи не оставит битый файл, из-за
    которого пришлось бы логиниться заново.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path).expanduser()

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> SessionState | None:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        if not raw.strip():
            return None
        try:
            return SessionState.from_dict(json.loads(raw))
        except (json.JSONDecodeError, KeyError, ValueError):
            # Битый или несовместимый файл — не повод падать: клиент просто
            # авторизуется заново и перезапишет его.
            return None

    def save(self, state: SessionState) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(state.to_dict(), ensure_ascii=False, indent=2)

        fd, tmp_name = tempfile.mkstemp(dir=self._path.parent, prefix=".lknpd-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.chmod(tmp_name, stat.S_IRUSR | stat.S_IWUSR)
            os.replace(tmp_name, self._path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def clear(self) -> None:
        self._path.unlink(missing_ok=True)

    def __repr__(self) -> str:
        return f"JsonFileTokenStorage(path={str(self._path)!r})"
