from __future__ import annotations

from typing import Any, TypedDict

from .schemas import (
    AgentDecision,
    AppointmentAction,
    CallStatus,
    RepairDetails,
)


class RepairOSState(TypedDict, total=False):
    # Identity and original booking
    customer_id: str
    visit_id: str
    customer_name: str
    customer_phone: str
    original_slot_id: str

    # Customer input
    raw_call_response: str
    customer_message: str

    # Intent Detection Agent output
    repair_message: str
    intent_customer_question: str
    intent_preferred_time: str | None

    # Calling Agent output
    call_status: str
    appointment_action: str
    appointment_confirmed: bool
    call_attempts: int
    opt_out: bool
    calling_message: str

    # Detail Agent output
    transcript: list[dict[str, str]]
    repair_details: dict[str, Any]

    # RAG Customer Support Agent output
    customer_question: str
    rag_answer: str
    rag_supported: bool
    rag_sources: list[dict[str, Any]]
    rag_requires_human: bool
    rag_reason: str
    rag_status: str

    # Decision Agent output
    decision: dict[str, Any]
    human_handoff: bool
    handoff_reason: str

    # Scheduling output
    technician_id: str
    assigned_slot_id: str
    schedule_status: str

    # Rescheduling interaction
    reschedule_options: list[dict[str, Any]]
    reschedule_selected_slot_id: str
    reschedule_acceptance_error: str

    # Workflow control and audit
    next_step: str
    workflow_status: str
    errors: list[str]
    trace_id: str