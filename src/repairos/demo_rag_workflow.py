
from repairos.workflows.customer_workflow import build_customer_workflow


def main():
    workflow = build_customer_workflow()

    initial_state = {
    "customer_id": "C104",
    "visit_id": "V104",
    "customer_name": "Sneha Das",
    "customer_phone": "+919800000104",
    "original_slot_id": "T01-S05",
    "raw_call_response": "1",
    "customer_message": (
        "My washing machine is not draining properly. "
        "My home is near Sector 14 market. "
        "Tomorrow between 2 PM and 3 PM works for me."
    ),
    "call_attempts": 0,
    "opt_out": False,
    "transcript": [],
    "errors": [],
    "trace_id": "repairos-success-002",
}
    
    print("\nStarting successful RepairOS workflow...\n")

    result = workflow.invoke(initial_state)

    print("\n========== SUCCESSFUL WORKFLOW ==========")
    print("Appointment:", result.get("appointment_action"))
    print("Repair details:", result.get("repair_details"))
    print("Decision:", result.get("decision"))
    print("Human handoff:", result.get("human_handoff"))
    print("Next step:", result.get("next_step"))
    print("Workflow status:", result.get("workflow_status"))
    print("Errors:", result.get("errors"))


if __name__ == "__main__":
    main()
