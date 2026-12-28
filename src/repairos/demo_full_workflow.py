
from repairos.workflows.customer_workflow import build_customer_workflow


def main():
    workflow = build_customer_workflow()

    initial_state = {
        "customer_id": "DEMO-C02",
        "visit_id": "DEMO-V02",
        "customer_name": "Demo Emergency Customer",
        "customer_phone": "9000000102",
        "original_slot_id": "T02-S07",
        "raw_call_response": "1",
        "customer_message": (
            "My washing machine is making a burning smell "
            "and smoke is coming out of it. "
            "I need help immediately."
        ),
        "call_attempts": 1,
        "opt_out": False,
        "transcript": [],
        "errors": [],
        "trace_id": "repairos-final-emergency-20261228-01",
    }

    result = workflow.invoke(initial_state)

    print("\n========== EMERGENCY DEMO RESULT ==========")

    for key in (
        "appointment_action",
        "appointment_confirmed",
        "next_step",
        "workflow_status",
        "human_handoff",
        "handoff_reason",
        "repair_details",
        "decision",
        "errors",
    ):
        print(f"{key}: {result.get(key)}")


if __name__ == "__main__":
    main()
