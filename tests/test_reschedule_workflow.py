from __future__ import annotations

from repairos.workflows import customer_workflow as workflow


class FakeStore:
    def __init__(self, *, options_result=None, acceptance_result=None):
        self.options_result = options_result or {
            "success": True,
            "reason": "ALTERNATIVES_FOUND",
            "options": [],
        }
        self.acceptance_result = acceptance_result or {
            "success": True,
            "reason": "RESCHEDULE_ACCEPTED",
            "technician_id": "TECH-2",
        }
        self.option_calls = []
        self.accept_calls = []

    def find_reschedule_options(self, **kwargs):
        self.option_calls.append(kwargs)
        return self.options_result

    def accept_reschedule(self, **kwargs):
        self.accept_calls.append(kwargs)
        return self.acceptance_result


def run_with_store(monkeypatch, store):
    monkeypatch.setattr(
        workflow,
        "persist_call_state",
        lambda operation: operation(store),
    )


def test_entry_router_sends_selected_slot_to_acceptance():
    state = {
        "appointment_action": "RESCHEDULE_REQUESTED",
        "reschedule_selected_slot_id": "SLOT-NEW",
        "workflow_status": "RESCHEDULE_OPTIONS_OFFERED",
    }

    assert workflow.route_workflow_entry(state) == "accept_reschedule"


def test_entry_router_sends_clarification_reply_back_to_detail_flow():
    state = {
        "appointment_action": "RESCHEDULE_REQUESTED",
        "workflow_status": "NEEDS_CLARIFICATION",
        "customer_message": "2 PM to 4 PM",
    }

    assert workflow.route_workflow_entry(state) == "reschedule_details_followup"


def test_entry_router_starts_call_for_new_interaction():
    assert workflow.route_workflow_entry({}) == "calling_agent"


def test_details_complete_offers_options_without_confirming_booking(monkeypatch):
    options = [
        {
            "slot_id": "SLOT-NEW",
            "technician_id": "TECH-2",
            "technician_name": "Technician Two",
            "service_date": "2026-12-29",
            "start_time": "14:00:00",
            "end_time": "15:00:00",
        }
    ]
    store = FakeStore(options_result={
        "success": True,
        "reason": "ALTERNATIVES_FOUND",
        "options": options,
    })
    run_with_store(monkeypatch, store)

    result = workflow.details_complete({
        "appointment_action": "RESCHEDULE_REQUESTED",
        "visit_id": "TEST-VISIT",
    })

    assert result["workflow_status"] == "RESCHEDULE_OPTIONS_OFFERED"
    assert result["reschedule_options"] == options
    assert result["appointment_confirmed"] is False
    assert "original appointment remains held" in result["calling_message"].lower()
    assert store.option_calls == [{"visit_id": "TEST-VISIT", "limit": 3}]


def test_accept_reschedule_persists_selected_slot(monkeypatch):
    store = FakeStore(acceptance_result={
        "success": True,
        "reason": "RESCHEDULE_ACCEPTED",
        "technician_id": "TECH-2",
    })
    run_with_store(monkeypatch, store)

    result = workflow.accept_reschedule({
        "visit_id": "TEST-VISIT",
        "reschedule_selected_slot_id": "SLOT-NEW",
    })

    assert result["workflow_status"] == "RESCHEDULE_CONFIRMED"
    assert result["appointment_confirmed"] is True
    assert result["assigned_slot_id"] == "SLOT-NEW"
    assert store.accept_calls == [{
        "visit_id": "TEST-VISIT",
        "new_slot_id": "SLOT-NEW",
    }]


def test_accept_reschedule_failure_keeps_customer_in_selection_flow(monkeypatch):
    store = FakeStore(acceptance_result={
        "success": False,
        "reason": "SLOT_NO_LONGER_AVAILABLE",
    })
    run_with_store(monkeypatch, store)

    result = workflow.accept_reschedule({
        "visit_id": "TEST-VISIT",
        "reschedule_selected_slot_id": "SLOT-NEW",
    })

    assert result["workflow_status"] == "RESCHEDULE_ACCEPTANCE_FAILED"
    assert result["next_step"] == "ASK_CUSTOMER_TO_SELECT_RESCHEDULE_SLOT"
    assert "SLOT_NO_LONGER_AVAILABLE" in result["reschedule_acceptance_error"]


def test_decision_router_prioritizes_human_review():
    state = {
        "decision": {"action": "HUMAN_REVIEW"},
        "repair_details": {},
    }

    assert workflow.route_after_decision(state) == "human_handoff"


def test_decision_router_requires_clarification_before_completion():
    state = {
        "decision": {"action": "ASSIGN_TECHNICIAN"},
        "repair_details": {
            "missing_fields": ["preferred_slot"],
            "needs_clarification": True,
        },
    }

    assert workflow.route_after_decision(state) == "clarification_handler"
