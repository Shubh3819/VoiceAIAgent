
from repairos.schemas import CallResult, CallStatus, AppointmentAction


CALL_PROMPT = (
    "Hello {customer_name}. Your repair visit is scheduled for tomorrow. "
    "Press 1 to confirm tomorrow's visit, "
    "2 to cancel, or 3 to reschedule."
)


def process_call_response(
    customer_name: str,
    response: str,
) -> CallResult:
    """
    Process one simulated customer call.

    Supported inputs:
    1 -> Confirm
    2 -> Cancel
    3 -> Reschedule
    7 or other invalid input -> Invalid input
    no_answer -> No answer
    opt_out -> Do not call again
    """

    raw_response = response.strip().lower()

    if raw_response in {"no_answer", "no answer", "timeout"}:
        return CallResult(
            status=CallStatus.NO_ANSWER,
            action=AppointmentAction.NO_RESPONSE,
            raw_response=response,
            message_to_customer="We could not reach you. We will try again later.",
        )

    if raw_response in {"opt_out", "do not call again", "stop"}:
        return CallResult(
            status=CallStatus.ANSWERED,
            action=AppointmentAction.OPT_OUT,
            raw_response=response,
            opt_out=True,
            message_to_customer=(
                "Your preference has been recorded. "
                "You will not receive further automated calls."
            ),
        )

    if raw_response == "1":
        return CallResult(
            status=CallStatus.ANSWERED,
            action=AppointmentAction.CONFIRMED,
            raw_response=response,
            message_to_customer=(
                "Thank you. Your visit is confirmed. "
                "We will collect a few details about your repair."
            ),
        )

    if raw_response == "2":
        return CallResult(
            status=CallStatus.ANSWERED,
            action=AppointmentAction.CANCELLED,
            raw_response=response,
            message_to_customer=(
                "Your cancellation request has been recorded."
            ),
        )

    if raw_response == "3":
        return CallResult(
            status=CallStatus.ANSWERED,
            action=AppointmentAction.RESCHEDULE_REQUESTED,
            raw_response=response,
            message_to_customer=(
                "Certainly. We will collect your preferred alternative time."
            ),
        )

    return CallResult(
        status=CallStatus.ANSWERED,
        action=AppointmentAction.INVALID_INPUT,
        raw_response=response,
        message_to_customer=(
            "Sorry, that is not a valid option. "
            "Please press 1 to confirm, 2 to cancel, or 3 to reschedule."
        ),
    )


def get_call_prompt(customer_name: str) -> str:
    return CALL_PROMPT.format(customer_name=customer_name)
