
from repairos.repositories.mongo_store import MongoStore


def main():
    store = MongoStore()

    try:
        transcript_id = store.save_transcript(
            customer_id="C101",
            visit_id="V101",
            messages=[
                {
                    "role": "customer",
                    "content": "My washing machine is not draining."
                },
                {
                    "role": "agent",
                    "content": "Could you share a nearby landmark?"
                }
            ],
            trace_id="test-trace-001",
        )

        extraction_id = store.save_extraction(
            customer_id="C101",
            visit_id="V101",
            extracted_details={
                "appliance": "Washing Machine",
                "issue_description": "Water is not draining",
                "landmark": "Near Sector 14 market",
                "preferred_slot": "Tomorrow after 3 PM",
            },
        )

        decision_id = store.save_decision(
            customer_id="C101",
            visit_id="V101",
            decision={
                "action": "ASSIGN_TECHNICIAN",
                "requires_human": False,
                "reason": "Required details are available.",
            },
        )

        escalation_id = store.save_human_escalation(
            customer_id="C102",
            visit_id="V102",
            reason="Customer reported a burning smell.",
            details={"appliance": "Refrigerator"},
        )

        print("MongoDB persistence test passed.")
        print("Transcript:", transcript_id)
        print("Extraction:", extraction_id)
        print("Decision:", decision_id)
        print("Escalation:", escalation_id)

        print("\nPending escalations:")
        for item in store.get_pending_escalations():
            print(item)

    finally:
        store.close()


if __name__ == "__main__":
    main()
