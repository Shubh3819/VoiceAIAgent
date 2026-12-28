
from __future__ import annotations

import os
from datetime import date, datetime, timedelta

import psycopg
from dotenv import load_dotenv

from .load_data import load_json


load_dotenv()


def resolve_service_date(value: str) -> date:
    """Convert TOMORROW or an ISO date into a PostgreSQL date."""

    if value.upper() == "TOMORROW":
        return date.today() + timedelta(days=1)

    return date.fromisoformat(value)


def seed_database() -> None:
    tomorrow = date.today() + timedelta(days=1)

    customers = load_json("customers.json")
    technicians = load_json("technicians.json")
    visits = load_json("visits.json")
    waiting_list = load_json("waiting_list.json")
    slots = load_json("slots.json")

    connection = psycopg.connect(
        host=os.getenv("POSTGRES_HOST"),
        port=os.getenv("POSTGRES_PORT"),
        dbname=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
    )

    try:
        with connection.transaction():

            with connection.cursor() as cursor:

                # 1. Insert customers
                for customer in customers:
                    cursor.execute(
                        """
                        INSERT INTO customers (
                            customer_id,
                            name,
                            phone,
                            language,
                            call_consent
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (customer_id)
                        DO UPDATE SET
                            name = EXCLUDED.name,
                            phone = EXCLUDED.phone,
                            language = EXCLUDED.language,
                            call_consent = EXCLUDED.call_consent;
                        """,
                        (
                            customer["customer_id"],
                            customer["name"],
                            customer["phone"],
                            customer["language"],
                            customer["call_consent"],
                        ),
                    )

                print(f"Customers processed: {len(customers)}")

                # 2. Insert technicians
                for technician in technicians:
                    cursor.execute(
                        """
                        INSERT INTO technicians (
                            technician_id,
                            name,
                            skills,
                            service_areas,
                            working_hours
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (technician_id)
                        DO UPDATE SET
                            name = EXCLUDED.name,
                            skills = EXCLUDED.skills,
                            service_areas = EXCLUDED.service_areas,
                            working_hours = EXCLUDED.working_hours;
                        """,
                        (
                            technician["technician_id"],
                            technician["name"],
                            technician["skills"],
                            technician["service_areas"],
                            technician["working_hours"],
                        ),
                    )

                print(f"Technicians processed: {len(technicians)}")

                # 3. Insert availability slots
                for slot in slots:
                    slot_date = resolve_service_date(slot["date"])

                    start_time, end_time = slot["time_window"].split("-")

                    cursor.execute(
                        """
                        INSERT INTO slots (
                            slot_id,
                            technician_id,
                            slot_date,
                            start_time,
                            end_time,
                            status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (slot_id)
                        DO UPDATE SET
                            technician_id = EXCLUDED.technician_id,
                            slot_date = EXCLUDED.slot_date,
                            start_time = EXCLUDED.start_time,
                            end_time = EXCLUDED.end_time,
                            status = EXCLUDED.status;
                        """,
                        (
                            slot["slot_id"],
                            slot["technician_id"],
                            slot_date,
                            datetime.strptime(start_time, "%H:%M").time(),
                            datetime.strptime(end_time, "%H:%M").time(),
                            slot["status"],
                        ),
                    )

                print(f"Slots processed: {len(slots)}")

                # 4. Insert existing visits
                for visit in visits:
                    service_date = resolve_service_date(
                        visit["service_date"]
                    )

                    cursor.execute(
                        """
                        INSERT INTO visits (
                            visit_id,
                            customer_id,
                            appliance,
                            service_date,
                            original_slot_id,
                            status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (visit_id)
                        DO UPDATE SET
                            customer_id = EXCLUDED.customer_id,
                            appliance = EXCLUDED.appliance,
                            service_date = EXCLUDED.service_date,
                            original_slot_id = EXCLUDED.original_slot_id,
                            status = EXCLUDED.status,
                            updated_at = NOW();
                        """,
                        (
                            visit["visit_id"],
                            visit["customer_id"],
                            visit["appliance"],
                            service_date,
                            visit["original_slot_id"],
                            visit["status"],
                        ),
                    )

                print(f"Visits processed: {len(visits)}")

                # 5. Insert waiting-list entries
                for entry in waiting_list:
                    cursor.execute(
                        """
                        INSERT INTO waiting_list (
                            waiting_id,
                            customer_id,
                            appliance,
                            priority,
                            status
                        )
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (waiting_id)
                        DO UPDATE SET
                            customer_id = EXCLUDED.customer_id,
                            appliance = EXCLUDED.appliance,
                            priority = EXCLUDED.priority,
                            status = EXCLUDED.status;
                        """,
                        (
                            entry["waiting_id"],
                            entry["customer_id"],
                            entry["appliance"],
                            entry["priority"],
                            entry["status"],
                        ),
                    )

                    # Replace preferences to avoid stale entries.
                    cursor.execute(
                        """
                        DELETE FROM waiting_list_preferences
                        WHERE waiting_id = %s;
                        """,
                        (entry["waiting_id"],),
                    )

                    # 6. Insert preferred slots in priority order
                    for position, slot_id in enumerate(
                        entry["preferred_slot_ids"],
                        start=1,
                    ):
                        cursor.execute(
                            """
                            INSERT INTO waiting_list_preferences (
                                waiting_id,
                                slot_id,
                                preference_order
                            )
                            VALUES (%s, %s, %s);
                            """,
                            (
                                entry["waiting_id"],
                                slot_id,
                                position,
                            ),
                        )

                print(f"Waiting-list entries processed: {len(waiting_list)}")

        print("\nDatabase seeding completed successfully!")
        print(f"Service date: {tomorrow}")
        print("Waiting-list preferences: 12")

    finally:
        connection.close()


if __name__ == "__main__":
    seed_database()
