
from repairos.agents.decision import run_decision_agent
from repairos.schemas import WorkflowAction


def make_details(**overrides):
    details = {
        "appliance": "Washing machine",
        "issue_description": "Water is not draining",
        "landmark": "Near Sector 14 market",
        "preferred_slot": "Tomorrow after 3 PM",
        "language": "hinglish",
        "urgency": "normal",
        "missing_fields": [],
        "requires_human": False,
        "needs_clarification": False,
        "clarification_question": None,
        "confidence": 0.95,
    }

    details.update(overrides)
    return details


def test_normal_case_proceeds_to_scheduling():
    decision = run_decision_agent(make_details())

    assert decision.action == WorkflowAction.ASSIGN_TECHNICIAN.value
    assert decision.requires_human is False


def test_emergency_requires_human_review():
    decision = run_decision_agent(
        make_details(
            urgency="emergency",
            requires_human=True,
        )
    )

    assert decision.action == WorkflowAction.HUMAN_REVIEW.value
    assert decision.requires_human is True
    assert decision.priority == "critical"


def test_urgent_case_requires_human_review():
    decision = run_decision_agent(
        make_details(urgency="urgent")
    )

    assert decision.action == WorkflowAction.HUMAN_REVIEW.value
    assert decision.requires_human is True


def test_missing_information_requires_clarification():
    decision = run_decision_agent(
        make_details(
            landmark=None,
            missing_fields=["landmark"],
            needs_clarification=True,
        )
    )

    assert decision.action == WorkflowAction.NEEDS_CLARIFICATION.value
    assert decision.requires_human is False


def test_low_confidence_requires_human_review():
    decision = run_decision_agent(
        make_details(confidence=0.40)
    )

    assert decision.action == WorkflowAction.HUMAN_REVIEW.value
    assert decision.requires_human is True


def test_unknown_urgency_requires_human_review():
    decision = run_decision_agent(
        make_details(urgency="unknown")
    )

    assert decision.action == WorkflowAction.HUMAN_REVIEW.value
    assert decision.requires_human is True
