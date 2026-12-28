from __future__ import annotations

from datetime import date, time
from typing import Any
from unittest.mock import MagicMock

import pytest

from repairos.repositories.postgres_store import PostgresStore


class FakeResult:
    def __init__(self, *, one: dict[str, Any] | None = None, rows=None):
        self._one = one
        self._rows = list(rows or [])

    def fetchone(self):
        return self._one

    def fetchall(self):
        return self._rows


class FakeCursor:
    def __init__(self, responses: dict[str, Any] | None = None):
        self.responses = responses or {}
        self.statements: list[tuple[str, Any]] = []
        self.last_sql = ""

    def execute(self, sql: str, params=None):
        self.last_sql = " ".join(sql.split()).lower()
        self.statements.append((self.last_sql, params))

        for marker, response in self.responses.items():
            if marker in self.last_sql:
                return FakeResult(one=response)

        return FakeResult()

    def fetchone(self):
        return None


class FakeConnection:
    def __init__(self, *, execute_results=None, cursor=None):
        self.execute_results = execute_results or []
        self.cursor_obj = cursor or FakeCursor()
        self.execute_calls: list[tuple[str, Any]] = []
        self._execute_index = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def transaction(self):
        return MagicMockContext()

    def cursor(self):
        return self.cursor_obj

    def execute(self, sql: str, params=None):
        normalized = " ".join(sql.split()).lower()
        self.execute_calls.append((normalized, params))
        if self._execute_index >= len(self.execute_results):
            return FakeResult()
        result = self.execute_results[self._execute_index]
        self._execute_index += 1
        return result


class MagicMockContext:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def make_store(monkeypatch, connection: FakeConnection) -> PostgresStore:
    store = PostgresStore()
    monkeypatch.setattr(store, "_connect", lambda: connection)
    return store


def test_mark_reschedule_requested_keeps_original_slot(monkeypatch):
    visit = {
        "visit_id": "TEST-VISIT",
        "original_slot_id": "OLD-SLOT",
        "status": "BOOKED",
    }
    cursor = FakeCursor({
        "select visit_id, original_slot_id, status": visit,
    })
    connection = FakeConnection(cursor=cursor)
    store = make_store(monkeypatch, connection)

    result = store.mark_reschedule_requested("TEST-VISIT")

    assert result == {
        "success": True,
        "reason": "RESCHEDULE_REQUESTED",
        "retained_slot_id": "OLD-SLOT",
    }
    update_calls = [
        (sql, params)
        for sql, params in cursor.statements
        if sql.startswith("update visits")
    ]
    assert len(update_calls) == 1
    assert update_calls[0][1] == ("TEST-VISIT",)


def test_find_reschedule_options_returns_only_eligible_slots(monkeypatch):
    visit = {
        "visit_id": "TEST-VISIT",
        "appliance": "microwave",
        "service_date": date(2026, 12, 29),
        "original_slot_id": "OLD-SLOT",
        "status": "RESCHEDULE_REQUESTED",
    }
    candidate_rows = [
        {
            "slot_id": "GOOD-SLOT",
            "technician_id": "TECH-1",
            "technician_name": "Technician One",
            "slot_date": date(2026, 12, 29),
            "start_time": time(14, 0),
            "end_time": time(15, 0),
            "slot_status": "AVAILABLE",
            "skills": ["microwave"],
            "service_areas": ["Gurugram"],
            "working_hours": ["09:00-18:00"],
            "is_active": True,
        },
        {
            "slot_id": "WRONG-SKILL",
            "technician_id": "TECH-2",
            "technician_name": "Technician Two",
            "slot_date": date(2026, 12, 29),
            "start_time": time(15, 0),
            "end_time": time(16, 0),
            "slot_status": "AVAILABLE",
            "skills": ["refrigerator"],
            "service_areas": ["Gurugram"],
            "working_hours": ["09:00-18:00"],
            "is_active": True,
        },
    ]
    connection = FakeConnection(execute_results=[
        FakeResult(one=visit),
        FakeResult(rows=candidate_rows),
    ])
    store = make_store(monkeypatch, connection)

    result = store.find_reschedule_options("TEST-VISIT", limit=3)

    assert result["success"] is True
    assert result["reason"] == "ALTERNATIVES_FOUND"
    assert result["original_slot_id"] == "OLD-SLOT"
    assert [option["slot_id"] for option in result["options"]] == ["GOOD-SLOT"]


def make_acceptance_connection(*, occupied_visit=None):
    visit = {
        "visit_id": "TEST-VISIT",
        "appliance": "microwave",
        "service_date": date(2026, 12, 29),
        "original_slot_id": "OLD-SLOT",
        "status": "RESCHEDULE_REQUESTED",
    }
    slot = {
        "slot_id": "NEW-SLOT",
        "technician_id": "TECH-2",
        "slot_date": date(2026, 12, 29),
        "start_time": time(14, 0),
        "end_time": time(15, 0),
        "slot_status": "AVAILABLE",
        "skills": ["microwave"],
        "service_areas": ["Gurugram"],
        "working_hours": ["09:00-18:00"],
        "is_active": True,
    }

    class AcceptanceCursor(FakeCursor):
        def execute(self, sql: str, params=None):
            normalized = " ".join(sql.split()).lower()
            self.last_sql = normalized
            self.statements.append((normalized, params))

            if "from visits" in normalized and "for update" in normalized:
                return FakeResult(one=visit)
            if "from slots s" in normalized and "for update of s" in normalized:
                return FakeResult(one=slot)
            if "where original_slot_id = %s" in normalized:
                return FakeResult(one=occupied_visit)
            if "from final_schedule" in normalized and "where slot_id = %s" in normalized:
                return FakeResult()
            if "from final_schedule" in normalized and "where visit_id = %s" in normalized:
                return FakeResult()
            return FakeResult()

    cursor = AcceptanceCursor()
    return FakeConnection(cursor=cursor), cursor


def test_accept_reschedule_moves_visit_and_schedule_atomically(monkeypatch):
    connection, cursor = make_acceptance_connection()
    store = make_store(monkeypatch, connection)

    result = store.accept_reschedule("TEST-VISIT", "NEW-SLOT")

    assert result == {
        "success": True,
        "reason": "RESCHEDULE_ACCEPTED",
        "visit_id": "TEST-VISIT",
        "old_slot_id": "OLD-SLOT",
        "new_slot_id": "NEW-SLOT",
        "technician_id": "TECH-2",
    }

    updates = [sql for sql, _ in cursor.statements if sql.startswith("update ")]
    assert any(sql.startswith("update visits") for sql in updates)
    assert any(sql.startswith("update slots") for sql in updates)
    assert any(
        sql.startswith(("update final_schedule", "insert into final_schedule"))
        for sql, _ in cursor.statements
    )


def test_accept_reschedule_rejects_slot_taken_after_offer(monkeypatch):
    connection, cursor = make_acceptance_connection(
        occupied_visit={"occupied": 1}
    )
    store = make_store(monkeypatch, connection)

    result = store.accept_reschedule("TEST-VISIT", "NEW-SLOT")

    assert result == {
        "success": False,
        "reason": "SLOT_NO_LONGER_AVAILABLE",
    }
    assert not any(
        sql.startswith("update visits")
        for sql, _ in cursor.statements
    )
    assert not any(
        sql.startswith("update slots")
        for sql, _ in cursor.statements
    )


def test_find_reschedule_options_rejects_invalid_limit(monkeypatch):
    store = PostgresStore()

    result = store.find_reschedule_options("TEST-VISIT", limit=0)

    assert result == {"success": False, "reason": "INVALID_LIMIT"}
