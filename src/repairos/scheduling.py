from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from repairos.repositories.postgres_store import PostgresStore


ACTIVE_VISIT_STATUSES = {
    "BOOKED",
    "CONFIRMED",
    "HUMAN_REVIEW",
    "PROPOSED_PENDING_ACCEPTANCE",
}


def load_json(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def normalize(value: str) -> str:
    return value.strip().casefold()


def _build_json_schedule(data_dir: Path) -> dict[str, Any]:
    """Build an in-memory schedule from mock JSON data (used by unit tests)."""
    technicians = load_json(data_dir / "technicians.json")
    visits = load_json(data_dir / "visits.json")
    slots = load_json(data_dir / "slots.json")
    waiting_list = load_json(data_dir / "waiting_list.json")
    customers = load_json(data_dir / "customers.json")

    technician_by_id = {
        technician["technician_id"]: technician
        for technician in technicians
    }
    customer_by_id = {
        customer["customer_id"]: customer
        for customer in customers
    }
    slot_by_id = {
        slot["slot_id"]: slot
        for slot in slots
    }

    visits_by_slot: dict[str, list[dict[str, Any]]] = {}
    for visit in visits:
        visits_by_slot.setdefault(
            visit["original_slot_id"], []
        ).append(visit)

    occupied_slot_ids = set()
    for slot_id, slot_visits in visits_by_slot.items():
        if any(
            visit["status"] in ACTIVE_VISIT_STATUSES
            for visit in slot_visits
        ):
            occupied_slot_ids.add(slot_id)

    for slot in slots:
        slot_id = slot["slot_id"]
        if slot["status"] == "BOOKED" and slot_id not in visits_by_slot:
            occupied_slot_ids.add(slot_id)

    available_slot_ids = set()
    for slot in slots:
        slot_id = slot["slot_id"]
        if slot_id in occupied_slot_ids:
            continue

        if slot["status"] == "AVAILABLE":
            available_slot_ids.add(slot_id)
        elif (
            slot["status"] == "BOOKED"
            and slot_id in visits_by_slot
            and all(
                visit["status"] == "CANCELLED"
                for visit in visits_by_slot[slot_id]
            )
        ):
            available_slot_ids.add(slot_id)

    eligible_entries = sorted(
        (
            entry for entry in waiting_list
            if entry["status"] == "WAITING"
        ),
        key=lambda entry: (
            entry["priority"],
            entry["waiting_id"],
        ),
    )

    assignments = []
    unassigned = []

    for entry in eligible_entries:
        appliance = normalize(entry["appliance"])
        selected_slot = None
        selected_technician = None

        for preferred_slot_id in entry["preferred_slot_ids"]:
            if preferred_slot_id not in available_slot_ids:
                continue

            slot = slot_by_id.get(preferred_slot_id)
            if slot is None:
                continue

            technician = technician_by_id.get(slot["technician_id"])
            if technician is None:
                continue

            technician_skills = {
                normalize(skill) for skill in technician["skills"]
            }
            if appliance not in technician_skills:
                continue

            selected_slot = slot
            selected_technician = technician
            break

        customer = customer_by_id.get(entry["customer_id"], {})

        if selected_slot is None:
            unassigned.append({
                "waiting_id": entry["waiting_id"],
                "customer_id": entry["customer_id"],
                "customer_name": customer.get("name"),
                "appliance": entry["appliance"],
                "reason": (
                    "No available preferred slot with a "
                    "qualified technician."
                ),
            })
            continue

        selected_slot_id = selected_slot["slot_id"]
        available_slot_ids.remove(selected_slot_id)

        assignments.append({
            "waiting_id": entry["waiting_id"],
            "customer_id": entry["customer_id"],
            "customer_name": customer.get("name"),
            "appliance": entry["appliance"],
            "technician_id": selected_technician["technician_id"],
            "technician_name": selected_technician["name"],
            "slot_id": selected_slot_id,
            "time_window": selected_slot["time_window"],
            "status": "PROPOSED_PENDING_ACCEPTANCE",
            "reason": (
                "Preferred slot is available and the technician "
                "has the required appliance skill."
            ),
        })

    existing_schedule = []
    for visit in visits:
        if visit["status"] == "CANCELLED":
            continue

        slot = slot_by_id.get(visit["original_slot_id"])
        if slot is None:
            continue

        technician = technician_by_id.get(slot["technician_id"])
        customer = customer_by_id.get(visit["customer_id"], {})

        existing_schedule.append({
            "visit_id": visit["visit_id"],
            "customer_id": visit["customer_id"],
            "customer_name": customer.get("name"),
            "appliance": visit["appliance"],
            "technician_id": slot["technician_id"],
            "technician_name": technician["name"] if technician else None,
            "slot_id": slot["slot_id"],
            "time_window": slot["time_window"],
            "status": visit["status"],
        })

    final_schedule = existing_schedule + assignments
    final_schedule.sort(
        key=lambda item: (
            item["technician_id"],
            item["time_window"],
        )
    )

    return {
        "date": "TOMORROW",
        "existing_visit_count": len(existing_schedule),
        "waiting_list_assignment_count": len(assignments),
        "unassigned_count": len(unassigned),
        "schedule": final_schedule,
        "proposed_assignments": assignments,
        "unassigned_customers": unassigned,
        "storage": "JSON_TEST_MODE",
    }


def _build_database_schedule(store: PostgresStore) -> dict[str, Any]:
    """
    Build tomorrow's schedule from PostgreSQL.

    Slot proposals are created through PostgresStore.propose_waiting_list_slot(),
    which locks the waiting-list and slot rows in a transaction. This is the
    production path and prevents two customers receiving the same slot.
    """
    target_date = date.today() + timedelta(days=1)

    # Fetch all current active appointments, including BOOKED visits that have
    # not yet been confirmed by the calling agent.
    with store._connect() as connection:
        existing_rows = connection.execute(
            """
            SELECT
                v.visit_id,
                v.customer_id,
                c.name AS customer_name,
                v.appliance,
                v.status,
                s.slot_id,
                s.start_time,
                s.end_time,
                s.technician_id,
                t.name AS technician_name
            FROM visits v
            JOIN customers c
                ON c.customer_id = v.customer_id
            JOIN slots s
                ON s.slot_id = v.original_slot_id
            JOIN technicians t
                ON t.technician_id = s.technician_id
            WHERE v.service_date = %s
              AND v.status = ANY(%s)
            ORDER BY t.technician_id, s.start_time;
            """,
            (target_date, sorted(ACTIVE_VISIT_STATUSES)),
        ).fetchall()

    existing_schedule = []
    for row in existing_rows:
        existing_schedule.append({
            "visit_id": row["visit_id"],
            "customer_id": row["customer_id"],
            "customer_name": row["customer_name"],
            "appliance": row["appliance"],
            "technician_id": row["technician_id"],
            "technician_name": row["technician_name"],
            "slot_id": row["slot_id"],
            "time_window": (
                f'{row["start_time"].strftime("%H:%M")}-'
                f'{row["end_time"].strftime("%H:%M")}'
            ),
            "status": row["status"],
        })

    # Candidates are already ordered by priority in the repository.
    candidates = store.get_waiting_list_candidates()
    assignments = []
    unassigned = []

    for candidate in candidates:
        result = store.propose_waiting_list_slot(
            waiting_id=candidate["waiting_id"],
            service_date=target_date,
        )

        if not result.get("success"):
            unassigned.append({
                "waiting_id": candidate["waiting_id"],
                "customer_id": candidate["customer_id"],
                "customer_name": candidate.get("customer_name"),
                "appliance": candidate["appliance"],
                "reason": result.get("reason", "SLOT_PROPOSAL_FAILED"),
            })
            continue

        proposal = result.get("proposal") or {}
        technician_id = result.get("technician_id")

        assignments.append({
            "visit_id": proposal.get("visit_id"),
            "waiting_id": candidate["waiting_id"],
            "customer_id": candidate["customer_id"],
            "customer_name": candidate.get("customer_name"),
            "appliance": candidate["appliance"],
            "technician_id": technician_id,
            "technician_name": None,
            "slot_id": proposal.get("original_slot_id"),
            "time_window": (
                f'{result["start_time"].strftime("%H:%M")}-'
                f'{result["end_time"].strftime("%H:%M")}'
                if result.get("start_time") and result.get("end_time")
                else None
            ),
            "status": proposal.get(
                "status", "PROPOSED_PENDING_ACCEPTANCE"
            ),
            "reason": (
                "First eligible preferred slot reserved transactionally; "
                "customer acceptance is still required."
            ),
        })

    # Resolve technician names for newly created proposals.
    technician_names = {}
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT technician_id, name FROM technicians;"
        ).fetchall()
        technician_names = {
            row["technician_id"]: row["name"] for row in rows
        }

    for assignment in assignments:
        assignment["technician_name"] = technician_names.get(
            assignment["technician_id"]
        )

    final_schedule = existing_schedule + assignments
    final_schedule.sort(
        key=lambda item: (
            item.get("technician_id") or "",
            item.get("time_window") or "",
        )
    )

    return {
        "date": target_date.isoformat(),
        "existing_visit_count": len(existing_schedule),
        "waiting_list_assignment_count": len(assignments),
        "unassigned_count": len(unassigned),
        "schedule": final_schedule,
        "proposed_assignments": assignments,
        "unassigned_customers": unassigned,
        "storage": "POSTGRESQL",
    }


def build_daily_schedule(data_dir=None):
    """
    Build tomorrow's technician schedule.

    Usage:
      build_daily_schedule()              -> PostgreSQL production mode
      build_daily_schedule(data_dir=...) -> JSON mock-data test mode

    PostgreSQL mode creates transactional waiting-list proposals. A proposal
    is not a confirmed customer appointment until accept_proposal(visit_id)
    is called after the customer accepts.
    """
    if data_dir is not None:
        return _build_json_schedule(Path(data_dir))

    store = PostgresStore()
    return _build_database_schedule(store)


if __name__ == "__main__":
    result = build_daily_schedule()
    print(json.dumps(result, indent=2, default=str))
