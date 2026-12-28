
from repairos.agents.calling import process_call_response
from repairos.schemas import AppointmentAction, CallStatus


def test_confirmation():
    result = process_call_response("Rahul", "1")
    assert result.action == AppointmentAction.CONFIRMED


def test_cancellation():
    result = process_call_response("Rahul", "2")
    assert result.action == AppointmentAction.CANCELLED


def test_reschedule():
    result = process_call_response("Rahul", "3")
    assert result.action == AppointmentAction.RESCHEDULE_REQUESTED


def test_invalid_key():
    result = process_call_response("Rahul", "7")
    assert result.action == AppointmentAction.INVALID_INPUT


def test_no_answer():
    result = process_call_response("Rahul", "no_answer")
    assert result.status == CallStatus.NO_ANSWER


def test_opt_out():
    result = process_call_response("Rahul", "stop")
    assert result.opt_out is True

def test_confirmation_conflict_routes_to_clarification():
    from repairos.workflows.customer_workflow import (
        calling_agent,
        route_after_call,
    )

    state = {
        "customer_name": "Rahul",
        "raw_call_response": "1",
        "customer_message": "Actually, I will not be home.",
        "call_attempts": 0,
        "errors": [],
    }

    result = calling_agent(state)
    updated_state = {**state, **result}

    assert updated_state["appointment_action"] == "CONFIRMED"
    assert updated_state["workflow_status"] == "CONFIRMATION_CONFLICT"
    assert route_after_call(updated_state) == "clarification_handler"