from repairos.workflows.customer_workflow import build_customer_workflow


def main():
    workflow = build_customer_workflow()

    test_cases = [
        {
            "customer_id": "C105",
            "visit_id": "V105",
            "customer_name": "Vikram Singh",
            "raw_call_response": "7",
        },
        {
            "customer_id": "C106",
            "visit_id": "V106",
            "customer_name": "Neha Kapoor",
            "raw_call_response": "no_answer",
        },
    ]

    for index, test_case in enumerate(test_cases, start=1):
        state = {
            **test_case,
            "call_attempts": 0,
            "trace_id": f"call-persistence-test-{index}",
        }

        print(f"\nRunning test case {index}: {test_case['raw_call_response']}")

        result = workflow.invoke(state)

        print("Action:", result.get("appointment_action"))
        print("Workflow:", result.get("workflow_status"))
        print("Errors:", result.get("errors", []))


if __name__ == "__main__":
    main()