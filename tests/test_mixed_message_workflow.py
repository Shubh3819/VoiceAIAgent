
import repairos.workflows.customer_workflow as workflow_module

from repairos.agents.intent_detection import IntentClassification
from repairos.schemas import (
    AgentDecision,
    RepairDetails,
    Urgency,
    WorkflowAction,
)


def test_mixed_customer_message_routes_to_detail_and_rag(monkeypatch):
    """
    Verify that one mixed customer message is correctly separated
    and routed through the complete LangGraph workflow.
    """

    # --------------------------------------------------
    # 1. Mock MongoDB and PostgreSQL persistence
    # --------------------------------------------------

    monkeypatch.setattr(
        workflow_module,
        "persist_to_mongodb",
        lambda operation: None,
    )

    monkeypatch.setattr(
        workflow_module,
        "persist_call_state",
        lambda operation: {
            "success": True,
            "result": None,
        },
    )

    # --------------------------------------------------
    # 2. Define the mixed customer message
    # --------------------------------------------------

    customer_message = (
        "My washing machine is not draining. "
        "How much is the inspection charge? "
        "The landmark is Sector 14 market. "
        "Tomorrow after 3 PM."
    )

    # --------------------------------------------------
    # 3. Mock Intent Detection Agent
    # --------------------------------------------------

    intent_result = IntentClassification(
        repair_message=(
            "My washing machine is not draining. "
            "The landmark is Sector 14 market. "
            "Tomorrow after 3 PM."
        ),
        customer_question=(
            "How much is the inspection charge?"
        ),
        preferred_time="Tomorrow after 3 PM",
    )

    monkeypatch.setattr(
        workflow_module,
        "classify_customer_intent",
        lambda message: intent_result,
    )

    # --------------------------------------------------
    # 4. Capture the Detail Agent input
    # --------------------------------------------------

    captured_repair_messages = []

    def mock_extract_repair_details(message):
        captured_repair_messages.append(message)

        return RepairDetails(
            appliance="Washing Machine",
            issue_description="Water is not draining",
            landmark="Near Sector 14 market",
            preferred_slot="Tomorrow after 3 PM",
            language="en",
            urgency=Urgency.NORMAL,
            missing_fields=[],
            requires_human=False,
            needs_clarification=False,
            confidence=0.95,
        )

    monkeypatch.setattr(
        workflow_module,
        "extract_repair_details",
        mock_extract_repair_details,
    )

    # --------------------------------------------------
    # 5. Capture the RAG Agent input
    # --------------------------------------------------

    captured_rag_questions = []

    def mock_answer_customer_question(question):
        captured_rag_questions.append(question)

        return {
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
        }

    monkeypatch.setattr(
        workflow_module,
        "answer_customer_question",
        mock_answer_customer_question,
    )

    # --------------------------------------------------
    # 6. Mock Decision Agent
    # --------------------------------------------------

    def mock_run_decision_agent(details):
        assert details["appliance"] == "Washing Machine"

        return AgentDecision(
            action=WorkflowAction.ASSIGN_TECHNICIAN,
            reason="All required repair details are available.",
            requires_human=False,
            priority="normal",
        )

    monkeypatch.setattr(
        workflow_module,
        "run_decision_agent",
        mock_run_decision_agent,
    )

    # --------------------------------------------------
    # 7. Build and execute the actual LangGraph workflow
    # --------------------------------------------------

    workflow = workflow_module.build_customer_workflow()

    initial_state = {
        "customer_id": "C101",
        "visit_id": "V101",
        "customer_name": "Rahul",
        "customer_phone": "9999999999",
        "raw_call_response": "1",
        "customer_message": customer_message,
        "trace_id": "mixed-message-integration-test",
        "errors": [],
    }

    result = workflow.invoke(initial_state)

    # --------------------------------------------------
    # 8. Verify Intent Detection output
    # --------------------------------------------------

    assert result["repair_message"] == (
        intent_result.repair_message
    )

    assert result["customer_question"] == (
        "How much is the inspection charge?"
    )

    assert result["intent_preferred_time"] == (
        "Tomorrow after 3 PM"
    )

    # --------------------------------------------------
    # 9. Verify Detail Agent received only repair details
    # --------------------------------------------------

    assert len(captured_repair_messages) == 1

    detail_input = captured_repair_messages[0]

    assert "washing machine" in detail_input.lower()
    assert "sector 14 market" in detail_input.lower()
    assert "tomorrow after 3 pm" in detail_input.lower()

    assert "inspection charge" not in detail_input.lower()

    # --------------------------------------------------
    # 10. Verify RAG received only the customer question
    # --------------------------------------------------

    assert captured_rag_questions == [
        "How much is the inspection charge?"
    ]

    # --------------------------------------------------
    # 11. Verify final workflow result
    # --------------------------------------------------

    assert result["rag_status"] == "ANSWERED"

    assert result["rag_supported"] is True

    assert "INR 299" in result["rag_answer"]

    assert result["repair_details"]["appliance"] == (
        "Washing Machine"
    )

    assert result["decision"]["action"] == (
        "ASSIGN_TECHNICIAN"
    )

    assert result["human_handoff"] is False

    assert result["next_step"] == "BUILD_SCHEDULE"

    assert result["workflow_status"] == (
        "READY_FOR_SCHEDULING"
    )
