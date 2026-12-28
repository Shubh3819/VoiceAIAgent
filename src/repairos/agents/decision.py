
from repairos.schemas import (
    AgentDecision,
    RepairDetails,
    Urgency,
    WorkflowAction,
)


CONFIDENCE_THRESHOLD = 0.65


def evaluate_repair_details(
    details: RepairDetails,
) -> AgentDecision:
    """
    Apply deterministic business rules to extracted repair details.

    The LLM extracts information.
    This function decides the next workflow action.
    """

    # Rule 1: Safety concerns always require human review.
    if details.requires_human or details.urgency == Urgency.EMERGENCY:
        return AgentDecision(
            action=WorkflowAction.HUMAN_REVIEW,
            reason=(
                "Potential safety hazard detected. "
                "A human operator must review the case."
            ),
            requires_human=True,
            priority="critical",
        )

    # Rule 2: Urgent repairs require human review.
    if details.urgency == Urgency.URGENT:
        return AgentDecision(
            action=WorkflowAction.HUMAN_REVIEW,
            reason=(
                "The repair has been classified as urgent "
                "and requires human review."
            ),
            requires_human=True,
            priority="high",
        )

    # Rule 3: Unknown urgency must not be assumed normal.
    if details.urgency == Urgency.UNKNOWN:
        return AgentDecision(
            action=WorkflowAction.HUMAN_REVIEW,
            reason=(
                "The urgency could not be established reliably."
            ),
            requires_human=True,
            priority="high",
        )

    # Rule 4: Incomplete information requires clarification.
    if details.needs_clarification or details.missing_fields:
        return AgentDecision(
            action=WorkflowAction.NEEDS_CLARIFICATION,
            reason=(
                "Required repair information is missing: "
                + ", ".join(details.missing_fields)
            ),
            requires_human=False,
            priority="normal",
        )

    # Rule 5: Low-confidence extraction requires human review.
    if details.confidence < CONFIDENCE_THRESHOLD:
        return AgentDecision(
            action=WorkflowAction.HUMAN_REVIEW,
            reason=(
                f"Extraction confidence ({details.confidence:.2f}) "
                "is below the accepted threshold."
            ),
            requires_human=True,
            priority="high",
        )

    # Rule 6: All checks passed. Continue to scheduling.
    return AgentDecision(
        action=WorkflowAction.ASSIGN_TECHNICIAN,
        reason=(
            "Repair details are complete, urgency is normal, "
            "and extraction confidence is acceptable. "
            "Proceed to technician scheduling."
        ),
        requires_human=False,
        priority="normal",
    )


def run_decision_agent(
    details_data: dict,
) -> AgentDecision:
    """
    Accept extracted JSON and return a validated decision.
    """

    details = RepairDetails.model_validate(details_data)

    return evaluate_repair_details(details)
