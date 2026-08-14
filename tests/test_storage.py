"""Тесты хранилищ сессии и журнала идемпотентности."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from lknpd.idempotency import InMemoryIdempotencyGuard, JsonFileIdempotencyGuard
from lknpd.transport.storage import (
    InMemoryTokenStorage,
    JsonFileTokenStorage,
    SessionState,
)


class TestSessionState:
    def test_roundtrip(self) -> None:
        state = SessionState(
            device_id="abc123",
            refresh_token="r-token",
            access_token="a-token",
            expires_at=datetime(2026, 8, 15, 12, 0, tzinfo=UTC),
            inn="123456789012",
        )
        restored = SessionState.from_dict(state.to_dict())
        assert restored == state

    def test_repr_masks_tokens(self) -> None:
        state = SessionState(
            device_id="abc", refresh_token="super-secret-refresh", access_token="secret-access"
        )
        text = repr(state)
        assert "super-secret-refresh" not in text
        assert "secret-access" not in text
        assert "abc" in text


class TestJsonFileTokenStorage:
    def test_missing_file_gives_none(self, tmp_path: Path) -> None:
        assert JsonFileTokenStorage(tmp_path / "absent.json").load() is None

    def test_save_and_load(self, tmp_path: Path) -> None:
        storage = JsonFileTokenStorage(tmp_path / "token.json")
        state = SessionState(
            device_id="dev-1",
            refresh_token="r",
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            inn="123456789012",
        )
        storage.save(state)
        loaded = storage.load()
        assert loaded is not None
        assert loaded.device_id == "dev-1"
        assert loaded.refresh_token == "r"
        assert loaded.inn == "123456789012"

    def test_creates_parent_directories(self, tmp_path: Path) -> None:
        storage = JsonFileTokenStorage(tmp_path / "nested" / "deep" / "token.json")
        storage.save(SessionState(device_id="dev-1"))
        assert storage.path.exists()

    def test_corrupted_file_does_not_raise(self, tmp_path: Path) -> None:
        """Битый файл — повод перелогиниться, а не уронить приложение."""
        path = tmp_path / "token.json"
        path.write_text("{ не json", encoding="utf-8")
        assert JsonFileTokenStorage(path).load() is None

    def test_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "token.json"
        path.write_text("", encoding="utf-8")
        assert JsonFileTokenStorage(path).load() is None

    def test_no_temp_files_left_behind(self, tmp_path: Path) -> None:
        storage = JsonFileTokenStorage(tmp_path / "token.json")
        storage.save(SessionState(device_id="dev-1"))
        storage.save(SessionState(device_id="dev-2"))
        leftovers = [p for p in tmp_path.iterdir() if p.suffix == ".tmp"]
        assert leftovers == []

    def test_clear(self, tmp_path: Path) -> None:
        storage = JsonFileTokenStorage(tmp_path / "token.json")
        storage.save(SessionState(device_id="dev-1"))
        storage.clear()
        assert storage.load() is None
        storage.clear()  # повторный вызов не должен падать


class TestInMemoryTokenStorage:
    def test_lifecycle(self) -> None:
        storage = InMemoryTokenStorage()
        assert storage.load() is None
        storage.save(SessionState(device_id="dev"))
        assert storage.load() is not None
        storage.clear()
        assert storage.load() is None


class TestIdempotencyGuards:
    def test_in_memory_lifecycle(self) -> None:
        guard = InMemoryIdempotencyGuard()
        assert guard.get("k") is None

        guard.begin("k", "fp")
        record = guard.get("k")
        assert record is not None
        assert record.status == "pending"
        assert record.receipt_uuid is None

        guard.complete("k", "uuid-1")
        record = guard.get("k")
        assert record is not None
        assert record.status == "done"
        assert record.receipt_uuid == "uuid-1"

        guard.discard("k")
        assert guard.get("k") is None

    def test_json_file_survives_new_instance(self, tmp_path: Path) -> None:
        """Защита обязана переживать перезапуск процесса."""
        path = tmp_path / "idem.json"
        JsonFileIdempotencyGuard(path).begin("order-1", "fp")
        JsonFileIdempotencyGuard(path).complete("order-1", "uuid-1")

        record = JsonFileIdempotencyGuard(path).get("order-1")
        assert record is not None
        assert record.status == "done"
        assert record.receipt_uuid == "uuid-1"

    def test_json_file_keeps_multiple_keys(self, tmp_path: Path) -> None:
        guard = JsonFileIdempotencyGuard(tmp_path / "idem.json")
        guard.begin("a", "fp-a")
        guard.begin("b", "fp-b")
        guard.complete("a", "uuid-a")

        assert guard.get("b") is not None
        assert guard.get("b").status == "pending"  # type: ignore[union-attr]
        assert guard.get("a").receipt_uuid == "uuid-a"  # type: ignore[union-attr]

    def test_json_file_skips_broken_record(self, tmp_path: Path) -> None:
        path = tmp_path / "idem.json"
        path.write_text(
            json.dumps({"good": {"status": "done", "receipt_uuid": "u"}, "bad": "не объект"}),
            encoding="utf-8",
        )
        guard = JsonFileIdempotencyGuard(path)
        assert guard.get("good") is not None
        assert guard.get("bad") is None

    def test_json_file_corrupted_returns_nothing(self, tmp_path: Path) -> None:
        path = tmp_path / "idem.json"
        path.write_text("{ битый", encoding="utf-8")
        assert JsonFileIdempotencyGuard(path).get("any") is None

    def test_discard_missing_key_is_safe(self, tmp_path: Path) -> None:
        JsonFileIdempotencyGuard(tmp_path / "idem.json").discard("absent")
