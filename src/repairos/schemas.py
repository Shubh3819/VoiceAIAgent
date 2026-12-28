from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, ConfigDict


class CallStatus(str, Enum):
    ANSWERED = "ANSWERED"
    NO_ANSWER = "NO_ANSWER"
    FAILED = "FAILED"


class AppointmentAction(str, Enum):
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    RESCHEDULE_REQUESTED = "RESCHEDULE_REQUESTED"
    INVALID_INPUT = "INVALID_INPUT"
    CONTRADICTORY = "CONTRADICTORY"
    OPT_OUT = "OPT_OUT"
    NO_RESPONSE = "NO_RESPONSE"


class WorkflowAction(str, Enum):
    ASSIGN_TECHNICIAN = "ASSIGN_TECHNICIAN"
    PROPOSE_ALTERNATIVES = "PROPOSE_ALTERNATIVES"
    FILL_FROM_WAITLIST = "FILL_FROM_WAITLIST"
    HUMAN_REVIEW = "HUMAN_REVIEW"
    RETRY_CALL = "RETRY_CALL"
    CANCELLED = "CANCELLED"
    OPT_OUT = "OPT_OUT"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"


class Urgency(str, Enum):
    NORMAL = "normal"
    URGENT = "urgent"
    EMERGENCY = "emergency"
    UNKNOWN = "unknown"


class CallResult(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    status: CallStatus
    action: AppointmentAction
    raw_response: str | None = None
    attempts: int = Field(default=1, ge=1)
    opt_out: bool = False
    message_to_customer: str



class RepairDetails(BaseModel):
    appliance: str | None = None
    issue_description: str | None = None
    landmark: str | None = None
    preferred_slot: str | None = None

    language: Literal["en", "hi", "hinglish", "unknown"] = "unknown"

    urgency: Urgency = Urgency.UNKNOWN

    missing_fields: list[str] = Field(default_factory=list)

    requires_human: bool = False
    needs_clarification: bool = False
    clarification_question: str | None = None

    confidence: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0
    )

class AgentDecision(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    action: WorkflowAction
    reason: str = Field(min_length=1)
    requires_human: bool = False
    priority: Literal["low", "normal", "high", "critical"] = "normal"
    proposed_slots: list[str] = Field(default_factory=list)
    technician_id: str | None = None
    assigned_slot_id: str | None = None


class Customer(BaseModel):
    customer_id: str
    name: str
    phone: str
    language: Literal["en", "hi", "hinglish"] = "en"
    call_consent: bool = True


class Technician(BaseModel):
    technician_id: str
    name: str
    skills: list[str]
    service_areas: list[str]
    working_hours: list[str]


class Visit(BaseModel):
    visit_id: str
    customer_id: str
    appliance: str
    service_date: str
    original_slot_id: str
    status: Literal[
        "BOOKED", "CONFIRMED", "CANCELLED", "RESCHEDULE_REQUESTED",
        "NO_ANSWER", "HUMAN_REVIEW", "COMPLETED"
    ] = "BOOKED"


class WaitingListEntry(BaseModel):
    waiting_id: str
    customer_id: str
    appliance: str
    preferred_slot_ids: list[str]
    priority: int = Field(ge=1)
    status: Literal["WAITING", "CONTACTED", "ASSIGNED", "DECLINED"] = "WAITING"
