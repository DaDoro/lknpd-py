"""Защита от повторной регистрации одного и того же дохода.

``POST /income`` не идемпотентен: ФНС не различает два одинаковых запроса и
создаст два чека. Опасен именно обрыв связи — ответ потерян, но чек мог быть
зарегистрирован. Слепой повтор в такой ситуации задваивает доход.

Журнал ведёт учёт попыток по ключу, который задаёт вызывающий код (обычно
идентификатор заказа или платежа):

* ``pending`` — запрос отправлен, исход неизвестен;
* ``done`` — чек зарегистрирован, сохранён его UUID.

Повтор с тем же ключом после ``done`` возвращает сохранённый результат, не
обращаясь к ФНС. Повтор после ``pending`` запускает поиск чека в ФНС — см.
:meth:`lknpd.resources.income.IncomeResource.create`.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from lknpd.utils.dt import parse_api_datetime

__all__ = [
    "IdempotencyGuard",
    "IdempotencyRecord",
    "InMemoryIdempotencyGuard",
    "JsonFileIdempotencyGuard",
    "RecordStatus",
]

RecordStatus = Literal["pending", "done"]


@dataclass(slots=True)
class IdempotencyRecord:
    """Запись журнала попыток."""

    key: str
    status: RecordStatus
    created_at: datetime
    fingerprint: str
    receipt_uuid: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "status": self.status,
            "created_at": self.created_at.isoformat(),
            "fingerprint": self.fingerprint,
            "receipt_uuid": self.receipt_uuid,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IdempotencyRecord:
        created_at = parse_api_datetime(data.get("created_at"))
        if created_at is None:
            created_at = datetime.now(UTC)
        return cls(
            key=data["key"],
            status=data.get("status", "pending"),
            created_at=created_at,
            fingerprint=data.get("fingerprint", ""),
            receipt_uuid=data.get("receipt_uuid"),
        )


@runtime_checkable
class IdempotencyGuard(Protocol):
    """Интерфейс журнала попыток регистрации дохода."""

    def get(self, key: str) -> IdempotencyRecord | None:
        """Возвращает запись по ключу или ``None``."""
        ...

    def begin(self, key: str, fingerprint: str) -> IdempotencyRecord:
        """Отмечает начало отправки. Запись обязана попасть в хранилище до запроса."""
        ...

    def complete(self, key: str, receipt_uuid: str) -> None:
        """Фиксирует успешную регистрацию чека."""
        ...

    def discard(self, key: str) -> None:
        """Удаляет запись — запрос заведомо не создал чек (ошибка валидации)."""
        ...


class InMemoryIdempotencyGuard:
    """Журнал в памяти процесса.

    Защищает от дублей только внутри одного запуска. Для cron и служб, которые
    перезапускаются, нужен :class:`JsonFileIdempotencyGuard`.
    """

    def __init__(self) -> None:
        self._records: dict[str, IdempotencyRecord] = {}

    def get(self, key: str) -> IdempotencyRecord | None:
        return self._records.get(key)

    def begin(self, key: str, fingerprint: str) -> IdempotencyRecord:
        record = IdempotencyRecord(
            key=key,
            status="pending",
            created_at=datetime.now(UTC),
            fingerprint=fingerprint,
        )
        self._records[key] = record
        return record

    def complete(self, key: str, receipt_uuid: str) -> None:
        if record := self._records.get(key):
            record.status = "done"
            record.receipt_uuid = receipt_uuid

    def discard(self, key: str) -> None:
        self._records.pop(key, None)


class JsonFileIdempotencyGuard:
    """Журнал в JSON-файле, переживающий перезапуск процесса.

    Файл целиком перечитывается и переписывается на каждой операции. Для
    типичной нагрузки самозанятого (единицы чеков в день) этого достаточно, а
    блокировок между процессами такой подход не требует. При интенсивной
    параллельной записи из нескольких процессов нужна реализация поверх БД.
    """

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path).expanduser()

    @property
    def path(self) -> Path:
        return self._path

    def _read_all(self) -> dict[str, IdempotencyRecord]:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        if not raw.strip():
            return {}
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(payload, dict):
            return {}

        records: dict[str, IdempotencyRecord] = {}
        for key, item in payload.items():
            if isinstance(item, dict):
                try:
                    records[key] = IdempotencyRecord.from_dict({**item, "key": key})
                except (KeyError, ValueError):
                    # Битую запись пропускаем: терять весь журнал из-за одной
                    # строки хуже, чем потерять эту строку.
                    continue
        return records

    def _write_all(self, records: dict[str, IdempotencyRecord]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {key: record.to_dict() for key, record in records.items()},
            ensure_ascii=False,
            indent=2,
        )
        fd, tmp_name = tempfile.mkstemp(dir=self._path.parent, prefix=".lknpd-idem-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                # Журнал должен пережить падение процесса — иначе запись
                # `pending` останется в буфере ОС и защита не сработает.
                os.fsync(fh.fileno())
            os.chmod(tmp_name, stat.S_IRUSR | stat.S_IWUSR)
            os.replace(tmp_name, self._path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise

    def get(self, key: str) -> IdempotencyRecord | None:
        return self._read_all().get(key)

    def begin(self, key: str, fingerprint: str) -> IdempotencyRecord:
        records = self._read_all()
        record = IdempotencyRecord(
            key=key,
            status="pending",
            created_at=datetime.now(UTC),
            fingerprint=fingerprint,
        )
        records[key] = record
        self._write_all(records)
        return record

    def complete(self, key: str, receipt_uuid: str) -> None:
        records = self._read_all()
        record = records.get(key)
        if record is None:
            record = IdempotencyRecord(
                key=key,
                status="done",
                created_at=datetime.now(UTC),
                fingerprint="",
            )
            records[key] = record
        record.status = "done"
        record.receipt_uuid = receipt_uuid
        self._write_all(records)

    def discard(self, key: str) -> None:
        records = self._read_all()
        if records.pop(key, None) is not None:
            self._write_all(records)

    def __repr__(self) -> str:
        return f"JsonFileIdempotencyGuard(path={str(self._path)!r})"
