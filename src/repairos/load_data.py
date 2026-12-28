from __future__ import annotations

import json
from pathlib import Path

from .schemas import Customer, Technician, Visit, WaitingListEntry

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def load_json(filename: str):
    with (DATA_DIR / filename).open("r", encoding="utf-8") as file:
        return json.load(file)


def validate_mock_data() -> None:
    customers = [Customer.model_validate(x) for x in load_json("customers.json")]
    technicians = [Technician.model_validate(x) for x in load_json("technicians.json")]
    visits = [Visit.model_validate(x) for x in load_json("visits.json")]
    waiting = [WaitingListEntry.model_validate(x) for x in load_json("waiting_list.json")]
    slots = load_json("slots.json")

    assert len(customers) == 14, f"Expected 14 total customers (10 booked + 4 waiting-list), got {len(customers)}"
    assert len(technicians) == 3, f"Expected 3 technicians, got {len(technicians)}"
    assert len(visits) == 10, f"Expected 10 visits, got {len(visits)}"
    assert len(waiting) == 4, f"Expected 4 waiting-list entries, got {len(waiting)}"

    customer_ids = {c.customer_id for c in customers}
    assert all(v.customer_id in customer_ids for v in visits)
    assert all(w.customer_id in customer_ids for w in waiting)

    slot_ids = {slot["slot_id"] for slot in slots}
    assert all(v.original_slot_id in slot_ids for v in visits)

    print("Mock data validation passed.")
    print(f"Customers: {len(customers)} | Technicians: {len(technicians)}")
    print(f"Visits: {len(visits)} | Waiting-list entries: {len(waiting)}")
    print(f"Availability slots: {len(slots)}")


if __name__ == "__main__":
    validate_mock_data()
