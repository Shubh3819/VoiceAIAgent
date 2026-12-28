
import json

from repairos.scheduling import build_daily_schedule


def main():
    result = build_daily_schedule()

    print("\nREPAIR OS - DAILY SCHEDULE")
    print("=" * 55)

    print(f"Date: {result['date']}")
    print(f"Existing visits: {result['existing_visit_count']}")
    print(
        "Waiting-list assignments:",
        result["waiting_list_assignment_count"],
    )
    print(f"Unassigned customers: {result['unassigned_count']}")

    print("\nPROPOSED WAITING-LIST ASSIGNMENTS")
    print("-" * 55)

    for assignment in result["proposed_assignments"]:
        print(
            f"{assignment['customer_name']} | "
            f"{assignment['appliance']} | "
            f"{assignment['technician_name']} | "
            f"{assignment['time_window']} | "
            f"{assignment['status']}"
        )

    print("\nUNASSIGNED CUSTOMERS")
    print("-" * 55)

    if not result["unassigned_customers"]:
        print("None")

    for customer in result["unassigned_customers"]:
        print(
            f"{customer['customer_name']}: "
            f"{customer['reason']}"
        )

    print("\nCOMPLETE SCHEDULE")
    print("-" * 55)

    print(
        json.dumps(
            result["schedule"],
            indent=4,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
