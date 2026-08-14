"""Тесты работы со временем."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta, timezone

import pytest

from lknpd.utils.dt import (
    ensure_aware,
    now_local,
    parse_api_datetime,
    to_api_datetime,
    to_local_iso,
)

MSK = timezone(timedelta(hours=3))


class TestToApiDatetime:
    def test_aware_datetime_is_preserved_exactly(self) -> None:
        """Главное отличие от референса: время операции не подменяется."""
        moment = datetime(2026, 8, 15, 14, 30, 0, tzinfo=MSK)
        assert to_api_datetime(moment) == moment
        assert to_local_iso(moment) == "2026-08-15T14:30:00+03:00"

    def test_naive_datetime_gets_local_tz_without_shifting_clock(self) -> None:
        moment = datetime(2026, 8, 15, 14, 30, 0)
        result = to_api_datetime(moment)
        assert result.tzinfo is not None
        assert (result.hour, result.minute) == (14, 30)

    def test_date_gets_noon_not_end_of_day(self) -> None:
        result = to_api_datetime(date(2026, 8, 15))
        assert (result.hour, result.minute, result.second) == (12, 0, 0)

    def test_date_accepts_explicit_time(self) -> None:
        result = to_api_datetime(date(2026, 8, 15), default_time=time(23, 59, 59))
        assert (result.hour, result.minute, result.second) == (23, 59, 59)

    def test_none_gives_now(self) -> None:
        before = now_local()
        result = to_api_datetime(None)
        assert before <= result <= now_local()
        assert result.tzinfo is not None

    def test_microseconds_stripped(self) -> None:
        moment = datetime(2026, 8, 15, 14, 30, 0, 123456, tzinfo=MSK)
        assert to_api_datetime(moment).microsecond == 0

    def test_bad_type(self) -> None:
        with pytest.raises(TypeError):
            to_api_datetime("2026-08-15")  # type: ignore[arg-type]


class TestEnsureAware:
    def test_aware_untouched(self) -> None:
        moment = datetime(2026, 8, 15, 14, 30, tzinfo=MSK)
        assert ensure_aware(moment) is moment

    def test_naive_gets_tz(self) -> None:
        assert ensure_aware(datetime(2026, 8, 15, 14, 30)).tzinfo is not None


class TestParseApiDatetime:
    def test_z_suffix(self) -> None:
        assert parse_api_datetime("2026-08-15T11:30:00Z") == datetime(
            2026, 8, 15, 11, 30, tzinfo=UTC
        )

    def test_offset(self) -> None:
        assert parse_api_datetime("2026-08-15T14:30:00+03:00") == datetime(
            2026, 8, 15, 14, 30, tzinfo=MSK
        )

    def test_with_milliseconds(self) -> None:
        parsed = parse_api_datetime("2026-08-15T14:30:00.562+03:00")
        assert parsed is not None
        assert parsed.microsecond == 562000

    def test_naive_string_stays_naive(self) -> None:
        parsed = parse_api_datetime("2026-08-15T14:30:00")
        assert parsed is not None
        assert parsed.tzinfo is None

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_empty_gives_none(self, value: str | None) -> None:
        assert parse_api_datetime(value) is None

    def test_garbage_raises(self) -> None:
        with pytest.raises(ValueError, match="Не удалось разобрать дату"):
            parse_api_datetime("вчера")
