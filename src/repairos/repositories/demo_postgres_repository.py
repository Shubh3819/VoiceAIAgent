from pprint import pprint

from repairos.repositories.postgres_store import PostgresStore


def main():
    store = PostgresStore()

    print("\n1. Creating a proposal for W201...")
    result = store.propose_waiting_list_slot("W201")
    pprint(result)

    if not result["success"]:
        print("\nProposal failed. Stop here and inspect the reason.")
        return

    proposal = result["proposal"]
    visit_id = proposal["visit_id"]

    print("\n2. Checking the selected slot...")
    print("Expected slot: T02-S06")
    print("Actual slot:", proposal["original_slot_id"])
    assert proposal["original_slot_id"] == "T02-S06"

    print("\n3. Accepting the proposal...")
    acceptance = store.accept_proposal(visit_id)
    pprint(acceptance)
    assert acceptance["success"] is True

    print("\n4. Checking the final schedule...")
    schedule = store.get_schedule()
    pprint(schedule)

    matching = [
        item for item in schedule
        if item["visit_id"] == visit_id
    ]
    assert len(matching) == 1

    print("\n5. Checking duplicate protection...")
    duplicate_attempt = store.propose_waiting_list_slot("W201")
    pprint(duplicate_attempt)
    assert duplicate_attempt["success"] is False

    print("\nAll PostgreSQL lifecycle checks passed.")


if __name__ == "__main__":
    main()