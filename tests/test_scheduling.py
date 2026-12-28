
import json
import shutil
from pathlib import Path

from repairos.scheduling import build_daily_schedule


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"


def test_all_waiting_customers_get_eligible_proposals():
    result = build_daily_schedule(DATA_DIR)

    assert result["existing_visit_count"] == 10
    assert result["waiting_list_assignment_count"] == 4
    assert result["unassigned_count"] == 0


def test_no_slot_is_assigned_twice():
    result = build_daily_schedule(DATA_DIR)

    assigned_slots = [
        item["slot_id"]
        for item in result["proposed_assignments"]
    ]

    assert len(assigned_slots) == len(set(assigned_slots))


def test_technician_has_required_skill():
    result = build_daily_schedule(DATA_DIR)

    technicians = {
        item["technician_id"]: item
        for item in json.loads(
            (DATA_DIR / "technicians.json").read_text(
                encoding="utf-8"
            )
        )
    }

    for assignment in result["proposed_assignments"]:
        technician = technicians[assignment["technician_id"]]

        assert assignment["appliance"] in technician["skills"]


def test_cancelled_visit_releases_its_slot(tmp_path):
    # Copy mock data so the original files remain unchanged.
    for filename in [
        "technicians.json",
        "visits.json",
        "slots.json",
        "waiting_list.json",
        "customers.json",
    ]:
        shutil.copy(DATA_DIR / filename, tmp_path / filename)

    visits_path = tmp_path / "visits.json"

    visits = json.loads(
        visits_path.read_text(encoding="utf-8")
    )

    # Cancel V104, which originally occupies T01-S05.
    for visit in visits:
        if visit["visit_id"] == "V104":
            visit["status"] = "CANCELLED"

    visits_path.write_text(
        json.dumps(visits, indent=2),
        encoding="utf-8",
    )

    result = build_daily_schedule(tmp_path)

    w201 = next(
        item
        for item in result["proposed_assignments"]
        if item["waiting_id"] == "W201"
    )

    assert w201["slot_id"] == "T01-S05"


def test_existing_bookings_are_preserved():
    result = build_daily_schedule(DATA_DIR)

    existing_ids = {
        item["visit_id"]
        for item in result["schedule"]
        if "visit_id" in item
    }

    assert len(existing_ids) == 10
    assert "V101" in existing_ids
    assert "V110" in existing_ids
