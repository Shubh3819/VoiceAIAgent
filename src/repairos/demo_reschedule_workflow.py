from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

from repairos.repositories.postgres_store import PostgresStore
from repairos.workflows.customer_workflow import build_customer_workflow


def load_visit_for_demo(visit_id: str) -> dict | None:
    """Read one existing booking and its customer details without changing it."""
    store = PostgresStore()
    with store._connect() as connection:
        return connection.execute(
            """
            SELECT
                v.visit_id,
                v.customer_id,
                c.name AS customer_name,
                c.phone AS customer_phone,
                c.call_consent,
                (
                    SELECT COALESCE(MAX(cr.attempt_number), 0)
                    FROM call_responses cr
                    WHERE cr.visit_id = v.visit_id
                ) AS previous_call_attempts,
                v.appliance,
                v.service_date,
                v.original_slot_id,
                v.status,
                s.start_time,
                s.end_time
            FROM visits v
            JOIN customers c ON c.customer_id = v.customer_id
            LEFT JOIN slots s ON s.slot_id = v.original_slot_id
            WHERE v.visit_id = %s;
            """,
            (visit_id,),
        ).fetchone()


def main() -> None:
    print("\n========== REPAIR OS RESCHEDULING DEMO ==========")
    print("This demo uses one existing booking. It does not seed or create records.")
    print("The initial lookup is read-only. The booking changes only after confirmation.\n")

    visit_id = input("Enter an existing visit ID to inspect: ").strip()
    if not visit_id:
        print("No visit ID supplied. Exiting without changes.")
        return

    try:
        visit = load_visit_for_demo(visit_id)
    except Exception as error:
        print(f"Could not read the booking: {type(error).__name__}: {error}")
        return

    if not visit:
        print("Visit not found. Exiting without changes.")
        return

    print("\nBooking found:")
    for field in (
        "visit_id",
        "customer_id",
        "customer_name",
        "customer_phone",
        "appliance",
        "service_date",
        "original_slot_id",
        "status",
        "call_consent",
        "previous_call_attempts",
    ):
        print(f"  {field}: {visit[field]}")

    if visit["status"] not in ("BOOKED", "CONFIRMED"):
        print("\nThis visit is not eligible for a new rescheduling request.")
        print("No changes were made.")
        return

    if not visit["call_consent"]:
        print("\nThis customer has not consented to automated calls.")
        print("No changes were made.")
        return

    tomorrow = date.today() + timedelta(days=1)
    if visit["service_date"] != tomorrow:
        print(
            f"\nThis demo is configured for tomorrow ({tomorrow}), but this "
            f"booking is for {visit['service_date']}."
        )
        print("No changes were made.")
        return

    # Avoid reusing bookings already used in previous demonstrations/tests.
    previously_used = {"V102", "V104", "V105", "V106", "DEMO-V01", "DEMO-V02"}
    if visit["visit_id"] in previously_used or visit["visit_id"].startswith("DEMO-"):
        print("\nThis visit ID is reserved/used by an earlier demo.")
        print("Choose a different eligible booking. No changes were made.")
        return

    print("\nThe next step will record a reschedule request for this visit.")
    approval = input("Proceed with this booking? Type YES to continue: ").strip().upper()
    if approval != "YES":
        print("Cancelled. No database changes were made.")
        return

    repair_message = input(
        "\nDescribe the appliance issue, landmark, and preferred time "
        "(English or Hindi):\n> "
    ).strip()
    if not repair_message:
        print("No repair details supplied. Exiting before workflow execution.")
        return

    workflow = build_customer_workflow()
    initial_state = {
        "customer_id": visit["customer_id"],
        "visit_id": visit["visit_id"],
        "customer_name": visit["customer_name"],
        "customer_phone": visit["customer_phone"],
        "original_slot_id": visit["original_slot_id"],
        "raw_call_response": "3",
        "customer_message": repair_message,
        "call_attempts": visit["previous_call_attempts"],
        "opt_out": False,
        "transcript": [],
        "errors": [],
        "trace_id": f"repairos-reschedule-{visit['visit_id']}-{uuid4().hex[:8]}",
    }

    print("\nProcessing the rescheduling request...")
    result = workflow.invoke(initial_state)

    # Support clarification as a separate customer turn. The workflow entry
    # router sends these replies directly to intent/detail extraction, so the
    # original call response is not saved a second time.
    max_clarification_turns = 3
    for turn in range(max_clarification_turns + 1):
        print("\n========== RESCHEDULING PROGRESS ==========")
        print(f"Workflow status: {result.get('workflow_status')}")
        print(f"Next step: {result.get('next_step')}")

        if result.get("human_handoff") or result.get("workflow_status") == "ESCALATED_TO_HUMAN":
            print("\nHUMAN REVIEW REQUIRED")
            print(result.get("handoff_reason") or "The case requires human review.")
            print("No alternative slots will be offered for this case.")
            print("The original appointment has not been transferred.")
            print(f"Errors: {result.get('errors', [])}")
            return

        if result.get("workflow_status") != "NEEDS_CLARIFICATION":
            break

        if turn >= max_clarification_turns:
            print("\nClarification limit reached. No slot transfer was attempted.")
            print(f"Last clarification: {result.get('calling_message', '')}")
            return

        print("\nCLARIFICATION REQUIRED")
        print(result.get("calling_message", "Please provide more precise repair details."))
        clarification = input("\nCustomer clarification (English or Hindi):\n> ").strip()
        if not clarification:
            print("No clarification supplied. The original appointment remains held.")
            return

        follow_up_state = dict(result)
        follow_up_state.update(
            {
                "customer_message": clarification,
                "customer_question": "",
                "repair_message": "",
                "intent_customer_question": "",
                "intent_preferred_time": None,
                "repair_details": {},
                "decision": {},
                "human_handoff": False,
                "handoff_reason": "",
                "workflow_status": "NEEDS_CLARIFICATION",
                "reschedule_selected_slot_id": "",
            }
        )
        print("\nProcessing clarification...")
        result = workflow.invoke(follow_up_state)

    print("\n========== ALTERNATIVE SLOTS ==========")
    print(result.get("calling_message", "No customer message returned."))

    options = result.get("reschedule_options", [])
    if result.get("workflow_status") != "RESCHEDULE_OPTIONS_OFFERED" or not options:
        print("\nNo selectable alternatives were returned. No slot transfer was attempted.")
        print(f"Errors: {result.get('errors', [])}")
        return

    for index, option in enumerate(options, start=1):
        print(
            f"{index}. {option['service_date']} "
            f"{option['start_time']}-{option['end_time']} "
            f"with {option['technician_name']} "
            f"(slot ID: {option['slot_id']})"
        )

    offered_slot_ids = {option["slot_id"] for option in options}
    selected_slot_id = input("\nEnter one of the offered slot IDs: ").strip()
    if selected_slot_id not in offered_slot_ids:
        print("That ID was not among the offered options. No transfer was attempted.")
        return

    accept = input(
        f"Confirm transfer from {visit['original_slot_id']} to "
        f"{selected_slot_id}? Type YES: "
    ).strip().upper()
    if accept != "YES":
        print("Selection not accepted. The original appointment remains held.")
        return

    follow_up_state = dict(result)
    follow_up_state.update(
        {
            "appointment_action": "RESCHEDULE_REQUESTED",
            "reschedule_selected_slot_id": selected_slot_id,
        }
    )

    print("\nSubmitting customer acceptance...")
    final_result = workflow.invoke(follow_up_state)

    print("\n========== RESCHEDULING RESULT ==========")
    for key in (
        "workflow_status",
        "next_step",
        "appointment_confirmed",
        "reschedule_selected_slot_id",
        "assigned_slot_id",
        "technician_id",
        "calling_message",
        "reschedule_acceptance_error",
        "errors",
    ):
        print(f"{key}: {final_result.get(key)}")


if __name__ == "__main__":
    main()
