
from types import SimpleNamespace

import repairos.workflows.customer_workflow as workflow_module


def make_extraction(requires_human=False):
    """Return a mock Detail Agent result."""

    details = {
        "appliance": "Washing Machine",
        "issue_description": "Water is not draining",
        "landmark": "Near Sector 14 market",
        "preferred_slot": "15:00-16:00",
        "language": "en",
        "urgency": "normal",
        "missing_fields": [],
        "requires_human": requires_human,
        "needs_clarification": False,
        "confidence": 0.95,
    }

    return SimpleNamespace(
        requires_human=requires_human,
        model_dump=lambda mode="json": details,
    )


def make_decision():
    """Return a mock successful Decision Agent result."""

    decision_data = {
        "action": "ASSIGN_TECHNICIAN",
        "reason": "All required details are available.",
        "requires_human": False,
        "priority": "normal",
        "proposed_slots": [],
        "technician_id": None,
        "assigned_slot_id": None,
    }

    return SimpleNamespace(
        requires_human=False,
        reason="All required details are available.",
        model_dump=lambda mode="json": decision_data,
    )


def setup_mock_workflow(monkeypatch, extraction=None):
    """Disable external API and database calls."""

    # Mock MongoDB persistence.
    monkeypatch.setattr(
        workflow_module,
        "persist_to_mongodb",
        lambda operation: None,
    )

    # Mock PostgreSQL state persistence.
    monkeypatch.setattr(
        workflow_module,
        "persist_call_state",
        lambda operation: {
            "success": True,
            "result": None,
        },
        raising=False,
    )

    # Mock repair-detail extraction.
    monkeypatch.setattr(
        workflow_module,
        "extract_repair_details",
        lambda message: extraction or make_extraction(),
    )

    # Mock the Decision Agent.
    monkeypatch.setattr(
        workflow_module,
        "run_decision_agent",
        lambda details: make_decision(),
    )


def initial_state(question):
    return {
        "customer_id": "C101",
        "visit_id": "V101",
        "customer_name": "Rahul",
        "raw_call_response": "1",
        "customer_message": (
            "My washing machine is not draining. "
            "Landmark is Sector 14 market. "
            "Tomorrow after 3 PM."
        ),
        "customer_question": question,
        "trace_id": "mock-rag-test",
        "errors": [],
    }


def test_rag_success_continues_to_scheduling(monkeypatch):
    setup_mock_workflow(monkeypatch)

    monkeypatch.setattr(
        workflow_module,
        "answer_customer_question",
        lambda question: {
            "answer": (
                "The washing machine inspection charge is INR 299."
            ),
            "supported": True,
            "requires_human": False,
            "reason": None,
            "sources": [
                {
                    "source": "pricing.txt",
                    "category": "pricing",
                    "content": "Inspection charge: INR 299",
                }
            ],
        },
    )

    workflow = workflow_module.build_customer_workflow()

    result = workflow.invoke(
        initial_state(
            "What is the inspection charge for a washing machine?"
        )
    )

    assert result["rag_status"] == "ANSWERED"
    assert result["rag_supported"] is True
    assert "INR 299" in result["rag_answer"]
    assert result["human_handoff"] is False
    assert result["workflow_status"] == "READY_FOR_SCHEDULING"


def test_unsupported_rag_question_goes_to_human(monkeypatch):
    setup_mock_workflow(monkeypatch)

    monkeypatch.setattr(
        workflow_module,
        "answer_customer_question",
        lambda question: {
            "answer": None,
            "supported": False,
            "requires_human": True,
            "reason": "No reliable pricing information found.",
            "sources": [],
        },
    )

    workflow = workflow_module.build_customer_workflow()

    result = workflow.invoke(
        initial_state(
            "How much does compressor replacement cost?"
        )
    )

    assert result["rag_status"] == "HUMAN_REVIEW"
    assert result["rag_supported"] is False
    assert result["human_handoff"] is True
    assert result["workflow_status"] == "ESCALATED_TO_HUMAN"


def test_safety_case_bypasses_rag(monkeypatch):
    setup_mock_workflow(
        monkeypatch,
        extraction=make_extraction(requires_human=True),
    )

    def rag_should_not_run(question):
        raise AssertionError(
            "RAG must not run for a safety escalation."
        )

    monkeypatch.setattr(
        workflow_module,
        "answer_customer_question",
        rag_should_not_run,
    )

    workflow = workflow_module.build_customer_workflow()

    state = initial_state(
        "What should I do about the burning smell?"
    )

    state["customer_message"] = (
        "My refrigerator is producing a burning smell."
    )

    result = workflow.invoke(state)

    assert result["human_handoff"] is True
    assert result["workflow_status"] == "ESCALATED_TO_HUMAN"
    assert result.get("rag_status") is None
