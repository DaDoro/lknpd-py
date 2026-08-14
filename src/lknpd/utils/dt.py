"""Работа со временем.

ФНС ожидает ISO-8601 с явным смещением часового пояса, например
``2026-08-15T14:30:00+03:00``. Переданное время операции сохраняется как есть:
подмена его на конец суток (как делал референсный клиент) искажает реальное
время расчёта в чеке.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timezone

__all__ = [
    "DEFAULT_DATE_TIME",
    "ensure_aware",
    "now_local",
    "parse_api_datetime",
    "to_api_datetime",
    "to_local_iso",
]

#: Время дня, подставляемое к «голой» дате. Полдень выбран намеренно: он не
#: перескакивает в соседние сутки при любом пересчёте часовых поясов.
DEFAULT_DATE_TIME = time(12, 0, 0)


def _local_tz() -> timezone:
    """Текущее локальное смещение системы."""
    local = datetime.now().astimezone().tzinfo
    assert local is not None  # astimezone() всегда возвращает aware-объект
    offset = local.utcoffset(None)
    if offset is None:
        return UTC
    return timezone(offset)


def ensure_aware(value: datetime) -> datetime:
    """Дополняет naive-datetime локальным часовым поясом, aware — не трогает."""
    if value.tzinfo is None or value.tzinfo.utcoffset(value) is None:
        return value.replace(tzinfo=_local_tz())
    return value


def now_local() -> datetime:
    """Текущий момент с локальным часовым поясом, без микросекунд."""
    return datetime.now().astimezone().replace(microsecond=0)


def to_api_datetime(value: datetime | date | None, *, default_time: time | None = None) -> datetime:
    """Приводит вход к aware-``datetime``, пригодному для отправки в API.

    Args:
        value: ``datetime`` (сохраняется как есть), ``date`` (дополняется
            временем ``default_time``) или ``None`` (берётся текущий момент).
        default_time: Время дня для «голой» даты. По умолчанию — полдень.

    Returns:
        Aware-``datetime`` без микросекунд.
    """
    if value is None:
        return now_local()

    # datetime — подкласс date, поэтому проверяется первым.
    if isinstance(value, datetime):
        return ensure_aware(value).replace(microsecond=0)

    if isinstance(value, date):
        combined = datetime.combine(value, default_time or DEFAULT_DATE_TIME)
        return combined.replace(tzinfo=_local_tz())

    raise TypeError(f"Ожидался datetime, date или None, получено {type(value).__name__}")


def to_local_iso(value: datetime | date | None, *, default_time: time | None = None) -> str:
    """Форматирует момент времени в ISO-8601 со смещением — как ждёт ФНС."""
    return to_api_datetime(value, default_time=default_time).isoformat()


def parse_api_datetime(value: str | None) -> datetime | None:
    """Разбирает дату из ответа API.

    ФНС отдаёт время в нескольких форматах: с суффиксом ``Z``, со смещением
    ``+03:00`` и изредка вовсе без указания зоны. Возвращает ``None`` для
    пустого значения, чтобы не превращать отсутствие даты в ошибку.
    """
    if value is None:
        return None
    normalized = value.strip()
    if not normalized:
        return None
    if normalized.endswith(("Z", "z")):
        normalized = f"{normalized[:-1]}+00:00"
    try:
        return datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"Не удалось разобрать дату из ответа API: {value!r}") from exc
