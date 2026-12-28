from typing import Literal, Callable

from langgraph.graph import StateGraph, START, END

from repairos.state import RepairOSState
from repairos.schemas import AgentDecision, WorkflowAction

from repairos.agents.calling import process_call_response
from repairos.agents.intent_detection import classify_customer_intent
from repairos.agents.detail_collection import extract_repair_details
from repairos.agents.decision import run_decision_agent
from repairos.repositories.postgres_store import PostgresStore

from repairos.repositories.mongo_store import MongoStore
from repairos.rag.answer_generator import answer_customer_question


# ==================================================
# MONGODB PERSISTENCE HELPER
# ==================================================

def persist_to_mongodb(
    operation: Callable[[MongoStore], None],
) -> str | None:
    """
    Execute a MongoDB persistence operation.

    Returns an error message if persistence fails.
    Always closes the MongoDB connection.
    """

    store = None

    try:
        store = MongoStore()
        operation(store)
        return None

    except Exception as error:
        return f"MongoDB persistence error: {str(error)}"

    finally:
        if store is not None:
            store.close()

def persist_call_state(
    operation: Callable[[PostgresStore], dict],
) -> dict:
    """Run a PostgreSQL state change and return a structured result."""
    try:
        store = PostgresStore()
        return operation(store)
    except Exception as error:
        return {
            "success": False,
            "reason": f"{type(error).__name__}: {error}",
        }
    
def persist_to_postgres(operation: Callable[[PostgresStore], None]) -> str | None:
    """
    Execute a PostgreSQL persistence operation.

    Returns an error message if persistence fails.
    """
    try:
        store = PostgresStore()
        operation(store)
        return None

    except Exception as error:
        return f"PostgreSQL persistence error: {type(error).__name__}: {error}"
    
def add_persistence_error(
    state: RepairOSState,
    error: str | None,
) -> list[str]:

    errors = list(state.get("errors", []))

    if error:
        errors.append(error)

    return errors


# ==================================================
# CONFIRMATION CONTRADICTION GUARD
# ==================================================

import re


def detect_confirmation_conflict(message: str) -> bool:
    """Detect explicit unavailability after a customer presses 1."""
    text = " ".join((message or "").lower().split())
    patterns = [
        r"\bactually\b.{0,80}\b(?:will not|won't|cannot|can't)\s+be\s+home\b",
        r"\b(?:will not|won't|cannot|can't)\s+be\s+home\b",
        r"\bnot\s+be\s+home\s+for\s+the\s+(?:visit|appointment)\b",
        r"\bnot\s+available\s+for\s+the\s+(?:visit|appointment)\b",
        r"\b(?:will not|won't|can't)\s+be\s+available\b",
        r"\bghar\s+par\s+nahi\s+(?:rahunga|rahungi|hunga|hungi)\b",
        r"\bmain\s+ghar\s+par\s+nahi\s+rahunga\b",
        r"\bmain\s+ghar\s+par\s+nahi\s+rahungi\b",
    ]
    return any(re.search(pattern, text) for pattern in patterns)


# ==================================================
# RESCHEDULING ENTRY ROUTER
# ==================================================

def route_workflow_entry(state: RepairOSState) -> Literal[
    "accept_reschedule",
    "reschedule_details_followup",
    "calling_agent",
]:
    """Route a new call, a clarification reply, or explicit slot acceptance."""
    if (
        state.get("appointment_action") == "RESCHEDULE_REQUESTED"
        and state.get("reschedule_selected_slot_id")
    ):
        return "accept_reschedule"

    # A clarification reply is a continuation of the existing reschedule
    # request, not a new phone call. Bypass Calling Agent so we do not create
    # a duplicate call-response record or increment the attempt count.
    if (
        state.get("appointment_action") == "RESCHEDULE_REQUESTED"
        and state.get("workflow_status") == "NEEDS_CLARIFICATION"
        and state.get("customer_message", "").strip()
    ):
        return "reschedule_details_followup"

    return "calling_agent"


# ==================================================
# NODE 1: CALLING AGENT
# ==================================================

def calling_agent(state: RepairOSState) -> dict:
    """Process the simulated customer's call response."""

    result = process_call_response(
        customer_name=state["customer_name"],
        response=state["raw_call_response"],
    )

    # Convert enum values into plain strings.
    action = (
        result.action.value
        if hasattr(result.action, "value")
        else str(result.action)
    )

    call_status = (
        result.status.value
        if hasattr(result.status, "value")
        else str(result.status)
    )

    # Do not confirm a booking if the customer contradicts the confirmation.
    confirmation_conflict = (
        action == "CONFIRMED"
        and detect_confirmation_conflict(state.get("customer_message", ""))
    )

    # Map workflow actions to PostgreSQL response types.
    response_type_map = {
        "CONFIRMED": "CONFIRMED",
        "CANCELLED": "CANCELLED",
        "RESCHEDULE_REQUESTED": "RESCHEDULE_REQUESTED",
        "NO_RESPONSE": "NO_ANSWER",
        "OPT_OUT": "OPT_OUT",
        "INVALID_INPUT": "INVALID_INPUT",
    }

    response_type = response_type_map.get(action)

    messages = [
        {
            "role": "customer",
            "content": state["raw_call_response"],
        },
        {
            "role": "agent",
            "content": result.message_to_customer,
        },
    ]

    # 1. Persist conversation transcript in MongoDB.
    mongo_error = persist_to_mongodb(
        lambda store: store.save_transcript(
            customer_id=state["customer_id"],
            visit_id=state["visit_id"],
            messages=messages,
            trace_id=state.get("trace_id"),
        )
    )

    # 2. Persist structured call outcome in PostgreSQL.
    postgres_error = None

    if response_type:
        attempt_number = state.get("call_attempts", 0) + 1

        postgres_error = persist_to_postgres(
            lambda store: store.save_call_response(
                visit_id=state["visit_id"],
                customer_id=state["customer_id"],
                attempt_number=attempt_number,
                raw_response=state["raw_call_response"],
                response_type=response_type,
                agent_message=result.message_to_customer,
            )
        )

    errors = list(state.get("errors", []))

    if mongo_error:
        errors.append(mongo_error)

    if postgres_error:
        errors.append(postgres_error)

    # Do not confirm the appointment here.
    # Confirmation is deferred until repair details pass validation and the
    # Decision Agent approves the case in details_complete().
    # A reschedule request is recorded without releasing the original slot.
    # The original booking remains held until the customer accepts an option.
    state_change_error = None

    if action == "RESCHEDULE_REQUESTED":
        state_change = persist_call_state(
            lambda store: store.mark_reschedule_requested(state["visit_id"])
        )
        if not state_change.get("success"):
            state_change_error = (
                "PostgreSQL reschedule update failed: "
                + str(state_change.get("reason", "Unknown error"))
            )

    if state_change_error:
        errors.append(state_change_error)

    return {
        "call_status": call_status,
        "appointment_action": action,
        "opt_out": result.opt_out,
        "calling_message": result.message_to_customer,
        "transcript": messages,
        "call_attempts": state.get("call_attempts", 0) + 1,
        "errors": errors,
        "workflow_status": (
            "CONFIRMATION_CONFLICT" if confirmation_conflict else "CALL_PROCESSED"
        ),
    }

def route_after_call(
    state: RepairOSState,
) -> Literal[
    "detail_agent",
    "cancel_handler",
    "retry_handler",
    "opt_out_handler",
    "clarification_handler",
    "invalid_handler",
]:
    """Choose the next node based on the customer's call response."""

    action = state["appointment_action"]

    if state.get("workflow_status") == "CONFIRMATION_CONFLICT":
        return "clarification_handler"

    if action in ("CONFIRMED", "RESCHEDULE_REQUESTED"):
        return "detail_agent"

    if action == "CANCELLED":
        return "cancel_handler"

    if action == "NO_RESPONSE":
        return "retry_handler"

    if action == "OPT_OUT":
        return "opt_out_handler"

    return "invalid_handler"


# ==================================================
# NODE 2: INTENT DETECTION AGENT
# ==================================================

def intent_detection_agent(state: RepairOSState) -> dict:
    """
    Separate repair information from customer support questions.

    The Intent Detection Agent identifies:
    - Repair-related information
    - Customer support questions
    - Preferred appointment time
    """

    message = state.get("customer_message", "").strip()

    if not message:
        return {
            "repair_message": "",
            "intent_customer_question": "",
            "intent_preferred_time": None,
        }

    # Preserve explicitly supplied RAG questions.
    # This keeps compatibility with existing callers and tests.
    if state.get("customer_question", "").strip():
        return {
            "repair_message": message,
            "intent_customer_question": state["customer_question"],
            "intent_preferred_time": None,
        }

    try:
        result = classify_customer_intent(message)

        question = result.customer_question.strip()

        return {
            "repair_message": result.repair_message,
            "intent_customer_question": question,
            "customer_question": question,
            "intent_preferred_time": result.preferred_time,
            "workflow_status": "INTENT_CLASSIFIED",
        }

    except Exception as error:

        return {
            "repair_message": message,
            "intent_customer_question": "",
            "intent_preferred_time": None,
            "errors": list(state.get("errors", [])) + [
                f"Intent detection error: {type(error).__name__}"
            ],
            "human_handoff": True,
            "handoff_reason": (
                "Customer intent could not be reliably classified."
            ),
            "workflow_status": "INTENT_DETECTION_FAILED",
        }


# ==================================================
# NODE 3: DETAIL COLLECTION AGENT
# ==================================================

def detail_agent(state: RepairOSState) -> dict:
    """Extract repair information using Gemini."""

    # After successful intent classification, pass only the repair-specific
    # portion to the Detail Agent. This prevents FAQ questions from polluting
    # repair extraction. On other paths, retain the original message so
    # safety statements and negations are not accidentally discarded.
    if (
        state.get("workflow_status") == "INTENT_CLASSIFIED"
        and state.get("repair_message", "").strip()
    ):
        customer_message = state["repair_message"].strip()
    else:
        customer_message = (
            state.get("customer_message")
            or state.get("repair_message", "")
        ).strip()

    if not customer_message:
        return {
            "repair_details": {},
            "next_step": "ASK_CUSTOMER_FOR_DETAILS",
            "workflow_status": "WAITING_FOR_DETAILS",
            "human_handoff": state.get("human_handoff", False),
        }

    try:
        extracted = extract_repair_details(customer_message)

        details = extracted.model_dump(mode="json")

        messages = [
            {
                "role": "customer",
                "content": customer_message,
            }
        ]

        def save_detail_records(store: MongoStore) -> None:

            store.save_transcript(
                customer_id=state["customer_id"],
                visit_id=state["visit_id"],
                messages=messages,
                trace_id=state.get("trace_id"),
            )

            store.save_extraction(
                customer_id=state["customer_id"],
                visit_id=state["visit_id"],
                extracted_details=details,
                trace_id=state.get("trace_id"),
            )

        persistence_error = persist_to_mongodb(
            save_detail_records
        )

        # IMPORTANT:
        # Preserve any previous human-handoff flag.
        # Intent detection failures must not be overwritten.
        previous_handoff = state.get("human_handoff", False)

        current_handoff = extracted.requires_human

        final_handoff = previous_handoff or current_handoff

        previous_reason = state.get("handoff_reason", "")

        if previous_reason:
            final_reason = previous_reason

        elif current_handoff:
            final_reason = "Safety-related issue detected."

        else:
            final_reason = ""

        return {
            "repair_details": details,
            "transcript": messages,
            "human_handoff": final_handoff,
            "handoff_reason": final_reason,
            "errors": add_persistence_error(
                state,
                persistence_error,
            ),
            "workflow_status": "DETAILS_EXTRACTED",
        }

    except Exception as error:

        existing_errors = list(state.get("errors", []))

        return {
            "errors": existing_errors + [
                f"Detail Agent error: {str(error)}"
            ],
            "human_handoff": True,
            "handoff_reason": "Detail extraction failed.",
            "workflow_status": "DETAIL_EXTRACTION_FAILED",
        }


# ==================================================
# NODE 4: RAG CUSTOMER SUPPORT AGENT
# ==================================================

def rag_qa_agent(state: RepairOSState) -> dict:
    """Answer customer questions using the knowledge base."""

    question = state.get("customer_question", "").strip()

    if not question:
        return {
            "rag_status": "SKIPPED",
            "rag_supported": False,
            "rag_requires_human": False,
        }

    try:
        result = answer_customer_question(question)

        answer = result.get("answer")
        supported = result.get("supported", False)
        requires_human = result.get("requires_human", True)
        reason = result.get("reason")

        status = (
            "ANSWERED"
            if supported and not requires_human
            else "HUMAN_REVIEW"
        )

        messages = [
            {
                "role": "customer",
                "content": question,
            },
            {
                "role": "agent",
                "content": (
                    answer
                    if status == "ANSWERED"
                    else (
                        "Your question has been forwarded "
                        "to a human support operator."
                    )
                ),
            },
        ]

        persistence_error = persist_to_mongodb(
            lambda store: store.save_transcript(
                customer_id=state["customer_id"],
                visit_id=state["visit_id"],
                messages=messages,
                trace_id=state.get("trace_id"),
            )
        )

        return {
            "rag_answer": answer,
            "rag_supported": supported,
            "rag_sources": result.get("sources", []),
            "rag_requires_human": requires_human,
            "rag_reason": reason or "",
            "rag_status": status,
            "calling_message": messages[-1]["content"],
            "transcript": messages,
            "human_handoff": (
                state.get("human_handoff", False)
                or requires_human
            ),
            "handoff_reason": (
                state.get("handoff_reason")
                or (
                    reason
                    or "Customer question requires human review."
                    if requires_human
                    else ""
                )
            ),
            "errors": add_persistence_error(
                state,
                persistence_error,
            ),
            "workflow_status": (
                "RAG_ANSWERED"
                if status == "ANSWERED"
                else "RAG_ESCALATED"
            ),
        }

    except Exception as error:

        return {
            "rag_status": "ERROR",
            "rag_supported": False,
            "rag_requires_human": True,
            "rag_reason": (
                f"RAG processing failed: {type(error).__name__}"
            ),
            "human_handoff": True,
            "handoff_reason": "RAG processing failed.",
            "workflow_status": "RAG_FAILED",
        }


# ==================================================
# ROUTING AFTER DETAIL EXTRACTION
# ==================================================

def route_after_detail_extraction(
    state: RepairOSState,
) -> Literal[
    "clarification_handler",
    "rag_qa_agent",
    "decision_agent",
]:
    """Route based on safety, customer questions and completeness."""

    # Safety or previous failures take priority.
    if state.get("human_handoff", False):
        return "decision_agent"

    # Run RAG only if a customer question exists.
    if state.get("customer_question", "").strip():
        return "rag_qa_agent"

    # Ask for missing information.
    if state.get("workflow_status") == "WAITING_FOR_DETAILS":
        return "clarification_handler"

    return "decision_agent"


# ==================================================
# NODE 5: DECISION AGENT
# ==================================================

def decision_agent(state: RepairOSState) -> dict:
    """Evaluate extracted information and choose the next action."""

    # Preserve previous safety flags and extraction failures.
    if state.get("human_handoff", False):

        decision = AgentDecision(
            action=WorkflowAction.HUMAN_REVIEW,
            reason=(
                state.get("handoff_reason")
                or "The case requires human review."
            ),
            requires_human=True,
            priority="critical",
        )

    else:

        try:
            decision = run_decision_agent(
                state.get("repair_details", {})
            )

        except Exception as error:

            decision = AgentDecision(
                action=WorkflowAction.HUMAN_REVIEW,
                reason=(
                    "Decision validation failed: "
                    + str(error)
                ),
                requires_human=True,
                priority="high",
            )

    decision_data = decision.model_dump(mode="json")

    persistence_error = persist_to_mongodb(
        lambda store: store.save_decision(
            customer_id=state["customer_id"],
            visit_id=state["visit_id"],
            decision=decision_data,
            trace_id=state.get("trace_id"),
        )
    )

    return {
        "decision": decision_data,
        "human_handoff": decision.requires_human,
        "handoff_reason": (
            decision.reason
            if decision.requires_human
            else ""
        ),
        "errors": add_persistence_error(
            state,
            persistence_error,
        ),
        "workflow_status": "DECISION_COMPLETED",
    }


def route_after_decision(
    state: RepairOSState,
) -> Literal[
    "human_handoff",
    "clarification_handler",
    "details_complete",
]:
    """Route based on the Decision Agent's result."""

    decision = state.get("decision", {})
    action = decision.get("action")

    # Human review always takes priority (for example, safety concerns).
    if action == WorkflowAction.HUMAN_REVIEW.value:
        return "human_handoff"

    # Never complete or confirm a booking while required details are missing
    # or the Detail Agent has explicitly requested clarification.
    details = state.get("repair_details", {}) or {}
    if details.get("missing_fields") or details.get("needs_clarification"):
        return "clarification_handler"

    if action == WorkflowAction.NEEDS_CLARIFICATION.value:
        return "clarification_handler"

    if action == WorkflowAction.ASSIGN_TECHNICIAN.value:
        return "details_complete"

    return "human_handoff"


# ==================================================
# WORKFLOW OUTCOME NODES
# ==================================================

def clarification_handler(state: RepairOSState) -> dict:
    """Prepare a clarification question for the customer."""

    details = state.get("repair_details", {})

    if state.get("workflow_status") == "CONFIRMATION_CONFLICT":
        question = (
            "You initially confirmed tomorrow's visit, but then said "
            "you will not be home. Would you like to cancel the visit "
            "or reschedule it? Your appointment slot is being held "
            "until you clarify."
        )
        return {
            "next_step": "ASK_CANCEL_OR_RESCHEDULE",
            "calling_message": question,
            "workflow_status": "CONFIRMATION_CONFLICT_NEEDS_CLARIFICATION",
        }

    question = details.get("clarification_question")

    if not question:

        missing = details.get("missing_fields", [])

        if missing:
            question = (
                "Please provide the following information: "
                + ", ".join(missing)
            )

        else:
            question = "Please provide your repair details."

    return {
        "next_step": "ASK_CUSTOMER_FOR_CLARIFICATION",
        "calling_message": question,
        "workflow_status": "NEEDS_CLARIFICATION",
    }


def human_handoff(state: RepairOSState) -> dict:
    """Save the case for human operator review."""

    reason = (
        state.get("handoff_reason")
        or "The case requires human review."
    )

    persistence_error = persist_to_mongodb(
        lambda store: store.save_human_escalation(
            customer_id=state["customer_id"],
            visit_id=state["visit_id"],
            reason=reason,
            details=state.get("repair_details", {}),
            trace_id=state.get("trace_id"),
        )
    )

    return {
        "human_handoff": True,
        "next_step": "HUMAN_REVIEW",
        "errors": add_persistence_error(
            state,
            persistence_error,
        ),
        "workflow_status": "ESCALATED_TO_HUMAN",
    }


def details_complete(state: RepairOSState) -> dict:
    """
    Finalize a confirmed visit or offer alternatives for a reschedule request.

    Reschedule alternatives are suggestions only. The original booking stays
    held until the customer explicitly selects an alternative.
    """

    if state.get("appointment_action") == "RESCHEDULE_REQUESTED":
        result = persist_call_state(
            lambda store: store.find_reschedule_options(
                visit_id=state["visit_id"],
                limit=3,
            )
        )

        if not result.get("success"):
            reason = (
                "Could not retrieve reschedule options: "
                + str(result.get("reason", "Unknown error"))
            )
            return {
                "human_handoff": True,
                "handoff_reason": reason,
                "next_step": "HUMAN_REVIEW",
                "errors": list(state.get("errors", [])) + [reason],
                "workflow_status": "RESCHEDULE_OPTIONS_FAILED",
            }

        options = result.get("options", [])

        if not options:
            return {
                "reschedule_options": [],
                "next_step": "NO_RESCHEDULE_OPTIONS",
                "calling_message": (
                    "No eligible alternative appointments are currently "
                    "available. Your original appointment is still being "
                    "held. A support operator will help you."
                ),
                "human_handoff": True,
                "handoff_reason": (
                    "No eligible alternative slot was available; the "
                    "original appointment remains retained."
                ),
                "workflow_status": "RESCHEDULE_NO_OPTIONS",
            }

        option_lines = [
            (
                f"{index}. {option['service_date']} "
                f"{option['start_time']}-{option['end_time']} "
                f"with {option['technician_name']} "
                f"(slot ID: {option['slot_id']})"
            )
            for index, option in enumerate(options, start=1)
        ]

        return {
            "reschedule_options": options,
            "next_step": "ASK_CUSTOMER_TO_SELECT_RESCHEDULE_SLOT",
            "calling_message": (
                "These alternative appointments are available:\n"
                + "\n".join(option_lines)
                + "\nPlease select one option by replying with its slot ID. "
                "Your original appointment remains held until you accept."
            ),
            "appointment_confirmed": False,
            "workflow_status": "RESCHEDULE_OPTIONS_OFFERED",
        }

    # This is the only point in the workflow that confirms a normal booking.
    if state.get("appointment_action") == "CONFIRMED":
        result = persist_call_state(
            lambda store: store.confirm_visit(state["visit_id"])
        )

        if not result.get("success"):
            reason = (
                "PostgreSQL appointment confirmation failed: "
                + str(result.get("reason", "Unknown error"))
            )
            return {
                "human_handoff": True,
                "handoff_reason": reason,
                "next_step": "HUMAN_REVIEW",
                "errors": list(state.get("errors", [])) + [reason],
                "workflow_status": "APPOINTMENT_CONFIRMATION_FAILED",
            }

        return {
            "next_step": "BUILD_SCHEDULE",
            "workflow_status": "READY_FOR_SCHEDULING",
            "appointment_confirmed": True,
        }

    return {
        "next_step": "BUILD_SCHEDULE",
        "workflow_status": "READY_FOR_SCHEDULING",
        "appointment_confirmed": False,
    }


def accept_reschedule(state: RepairOSState) -> dict:
    """Accept the customer's explicitly selected alternative transactionally."""

    selected_slot_id = (
        state.get("reschedule_selected_slot_id") or ""
    ).strip()

    if not selected_slot_id:
        return {
            "next_step": "ASK_CUSTOMER_TO_SELECT_RESCHEDULE_SLOT",
            "workflow_status": "RESCHEDULE_SELECTION_MISSING",
            "calling_message": (
                "Please reply with the slot ID of the alternative "
                "appointment you want."
            ),
        }

    result = persist_call_state(
        lambda store: store.accept_reschedule(
            visit_id=state["visit_id"],
            new_slot_id=selected_slot_id,
        )
    )

    if not result.get("success"):
        reason = (
            "Reschedule acceptance failed: "
            + str(result.get("reason", "Unknown error"))
        )
        return {
            "next_step": "ASK_CUSTOMER_TO_SELECT_RESCHEDULE_SLOT",
            "calling_message": (
                "That appointment could not be booked. It may no longer "
                "be available. Please choose another offered slot."
            ),
            "reschedule_acceptance_error": reason,
            "errors": list(state.get("errors", [])) + [reason],
            "workflow_status": "RESCHEDULE_ACCEPTANCE_FAILED",
        }

    return {
        "reschedule_selected_slot_id": selected_slot_id,
        "assigned_slot_id": selected_slot_id,
        "technician_id": result.get("technician_id", ""),
        "appointment_confirmed": True,
        "next_step": "RESCHEDULE_CONFIRMED",
        "calling_message": (
            "Your appointment has been successfully rescheduled."
        ),
        "workflow_status": "RESCHEDULE_CONFIRMED",
    }


# ==================================================
# OTHER CALLING AGENT HANDLERS
# ==================================================

def cancel_handler(state: RepairOSState) -> dict:
    """Cancel the visit and release its slot transactionally."""

    result = persist_call_state(
        lambda store: store.cancel_visit(state["visit_id"])
    )

    if result.get("success"):
        return {
            "next_step": "RELEASE_APPOINTMENT_SLOT",
            "workflow_status": "CANCELLED",
        }

    return {
        "next_step": "HUMAN_REVIEW",
        "human_handoff": True,
        "handoff_reason": (
            "The customer requested cancellation, but the booking "
            "could not be updated in PostgreSQL: "
            + str(result.get("reason", "Unknown error"))
        ),
        "errors": list(state.get("errors", [])) + [
            "PostgreSQL cancellation failed: "
            + str(result.get("reason", "Unknown error"))
        ],
        "workflow_status": "CANCELLATION_FAILED",
    }


def retry_handler(state: RepairOSState) -> dict:

    return {
        "next_step": "RETRY_CALL_LATER",
        "workflow_status": "NO_ANSWER",
    }


def opt_out_handler(state: RepairOSState) -> dict:
    """Persist the customer's do-not-call preference."""

    result = persist_call_state(
        lambda store: store.set_call_consent(
            customer_id=state["customer_id"],
            consent=False,
        )
    )

    if result.get("success"):
        return {
            "next_step": "SUPPRESS_FUTURE_CALLS",
            "workflow_status": "OPTED_OUT",
        }

    return {
        "next_step": "HUMAN_REVIEW",
        "human_handoff": True,
        "handoff_reason": (
            "The customer opted out, but the suppression preference "
            "could not be saved."
        ),
        "errors": list(state.get("errors", [])) + [
            "PostgreSQL opt-out persistence failed: "
            + str(result.get("reason", "Unknown error"))
        ],
        "workflow_status": "OPT_OUT_PERSISTENCE_FAILED",
    }


def invalid_handler(state: RepairOSState) -> dict:

    return {
        "next_step": "ASK_FOR_VALID_INPUT",
        "workflow_status": "INVALID_INPUT",
    }


# ==================================================
# BUILD LANGGRAPH WORKFLOW
# ==================================================

def build_customer_workflow():

    graph = StateGraph(RepairOSState)

    # Register nodes.
    graph.add_node("calling_agent", calling_agent)
    graph.add_node("intent_detection_agent", intent_detection_agent)
    graph.add_node("detail_agent", detail_agent)
    graph.add_node("rag_qa_agent", rag_qa_agent)
    graph.add_node("decision_agent", decision_agent)

    graph.add_node("clarification_handler", clarification_handler)
    graph.add_node("human_handoff", human_handoff)
    graph.add_node("details_complete", details_complete)
    graph.add_node("accept_reschedule", accept_reschedule)

    graph.add_node("cancel_handler", cancel_handler)
    graph.add_node("retry_handler", retry_handler)
    graph.add_node("opt_out_handler", opt_out_handler)
    graph.add_node("invalid_handler", invalid_handler)

    # Starting point: route new calls, clarification replies, and selections.
    graph.add_conditional_edges(
        START,
        route_workflow_entry,
        {
            "calling_agent": "calling_agent",
            "reschedule_details_followup": "intent_detection_agent",
            "accept_reschedule": "accept_reschedule",
        },
    )

    # Calling Agent routing.
    graph.add_conditional_edges(
        "calling_agent",
        route_after_call,
        {
            "detail_agent": "intent_detection_agent",
            "clarification_handler": "clarification_handler",
            "cancel_handler": "cancel_handler",
            "retry_handler": "retry_handler",
            "opt_out_handler": "opt_out_handler",
            "invalid_handler": "invalid_handler",
            },
    )

    # Intent Detection -> Detail Collection.
    graph.add_edge(
        "intent_detection_agent",
        "detail_agent",
    )

    # Detail Agent routing.
    graph.add_conditional_edges(
        "detail_agent",
        route_after_detail_extraction,
        {
            "clarification_handler": "clarification_handler",
            "rag_qa_agent": "rag_qa_agent",
            "decision_agent": "decision_agent",
        },
    )

    # RAG Agent routing.
    graph.add_conditional_edges(
        "rag_qa_agent",
        lambda state: (
            "human_handoff"
            if state.get("rag_requires_human", False)
            else "decision_agent"
        ),
        {
            "human_handoff": "human_handoff",
            "decision_agent": "decision_agent",
        },
    )

    # Decision Agent routing.
    graph.add_conditional_edges(
        "decision_agent",
        route_after_decision,
        {
            "human_handoff": "human_handoff",
            "clarification_handler": "clarification_handler",
            "details_complete": "details_complete",
        },
    )

    # Terminal nodes.
    terminal_nodes = [
        "clarification_handler",
        "human_handoff",
        "details_complete",
        "accept_reschedule",
        "cancel_handler",
        "retry_handler",
        "opt_out_handler",
        "invalid_handler",
    ]

    for node in terminal_nodes:
        graph.add_edge(node, END)

    return graph.compile()
