from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta
from typing import Any
from uuid import uuid4

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row


load_dotenv()


ACTIVE_VISIT_STATUSES = (
    "BOOKED",
    "CONFIRMED",
    "RESCHEDULE_REQUESTED",
    "HUMAN_REVIEW",
    "PROPOSED_PENDING_ACCEPTANCE",
)


class PostgresStore:
    """PostgreSQL persistence layer for RepairOS operational data."""

    def _connect(self) -> psycopg.Connection:
        """Create a PostgreSQL connection using the project's environment variables."""
        required = (
            "POSTGRES_HOST",
            "POSTGRES_PORT",
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
        )
        missing = [key for key in required if not os.getenv(key)]

        if missing:
            raise ValueError(
                f"Missing PostgreSQL environment variables: {', '.join(missing)}"
            )

        return psycopg.connect(
            host=os.getenv("POSTGRES_HOST"),
            port=os.getenv("POSTGRES_PORT"),
            dbname=os.getenv("POSTGRES_DB"),
            user=os.getenv("POSTGRES_USER"),
            password=os.getenv("POSTGRES_PASSWORD"),
            row_factory=dict_row,
        )

    @staticmethod
    def _tomorrow() -> date:
        return date.today() + timedelta(days=1)

    @staticmethod
    def _fits_working_hours(
        start_time: time,
        end_time: time,
        working_hours: list[str],
    ) -> bool:
        """Check whether a slot fits entirely inside a technician's working window."""
        for window in working_hours:
            try:
                window_start_text, window_end_text = window.split("-")
                window_start = time.fromisoformat(window_start_text)
                window_end = time.fromisoformat(window_end_text)
            except ValueError:
                continue

            if start_time >= window_start and end_time <= window_end:
                return True

        return False

    @staticmethod
    def _has_skill(skills: list[str], appliance: str) -> bool:
        return any(
            skill.strip().casefold() == appliance.strip().casefold()
            for skill in skills
        )

    def get_waiting_list_candidates(self) -> list[dict[str, Any]]:
        """Fetch waiting customers, ordered by priority, with their preferred slots."""
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    w.waiting_id,
                    w.customer_id,
                    c.name AS customer_name,
                    c.phone AS customer_phone,
                    w.appliance,
                    w.priority,
                    w.status,
                    COALESCE(
                        JSON_AGG(
                            JSON_BUILD_OBJECT(
                                'slot_id', p.slot_id,
                                'preference_order', p.preference_order,
                                'start_time', s.start_time,
                                'end_time', s.end_time,
                                'technician_id', s.technician_id
                            )
                            ORDER BY p.preference_order
                        ) FILTER (WHERE p.slot_id IS NOT NULL),
                        '[]'::json
                    ) AS preferred_slots
                FROM waiting_list w
                JOIN customers c
                    ON c.customer_id = w.customer_id
                LEFT JOIN waiting_list_preferences p
                    ON p.waiting_id = w.waiting_id
                LEFT JOIN slots s
                    ON s.slot_id = p.slot_id
                WHERE w.status = 'WAITING'
                GROUP BY
                    w.waiting_id,
                    w.customer_id,
                    c.name,
                    c.phone,
                    w.appliance,
                    w.priority,
                    w.status
                ORDER BY w.priority, w.waiting_id;
                """
            ).fetchall()

            return rows

    def propose_waiting_list_slot(
        self,
        waiting_id: str,
        service_date: date | None = None,
        service_area: str | None = None,
    ) -> dict[str, Any]:
        """
        Reserve the first eligible preferred slot for a waiting-list customer.

        The waiting-list row and candidate slot are locked inside one transaction.
        A proposal remains pending until the customer accepts it.

        service_area must be a verified area value. Do not pass an unverified
        free-text landmark as though it were a validated service area.
        """
        target_date = service_date or self._tomorrow()

        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                waiting = cursor.execute(
                    """
                    SELECT
                        w.waiting_id,
                        w.customer_id,
                        w.appliance,
                        w.status
                    FROM waiting_list w
                    WHERE w.waiting_id = %s
                    FOR UPDATE;
                    """,
                    (waiting_id,),
                ).fetchone()

                if not waiting:
                    return {
                        "success": False,
                        "reason": "WAITING_LIST_ENTRY_NOT_FOUND",
                    }

                # Idempotency: return the existing proposal instead of creating
                # another one if this operation is retried.
                if waiting["status"] == "PROPOSED":
                    existing = cursor.execute(
                        """
                        SELECT
                            visit_id,
                            customer_id,
                            appliance,
                            service_date,
                            original_slot_id,
                            status
                        FROM visits
                        WHERE source_waiting_id = %s;
                        """,
                        (waiting_id,),
                    ).fetchone()

                    return {
                        "success": existing is not None,
                        "reason": "PROPOSAL_ALREADY_EXISTS",
                        "proposal": existing,
                    }

                if waiting["status"] != "WAITING":
                    return {
                        "success": False,
                        "reason": f"WAITING_LIST_STATUS_{waiting['status']}",
                    }

                preferences = cursor.execute(
                    """
                    SELECT slot_id
                    FROM waiting_list_preferences
                    WHERE waiting_id = %s
                    ORDER BY preference_order;
                    """,
                    (waiting_id,),
                ).fetchall()

                for preference in preferences:
                    slot_id = preference["slot_id"]

                    # Lock the slot row. Concurrent attempts for this slot
                    # must wait until this transaction completes.
                    slot = cursor.execute(
                        """
                        SELECT
                            s.slot_id,
                            s.technician_id,
                            s.slot_date,
                            s.start_time,
                            s.end_time,
                            s.status AS slot_status,
                            t.skills,
                            t.service_areas,
                            t.working_hours,
                            t.is_active
                        FROM slots s
                        JOIN technicians t
                            ON t.technician_id = s.technician_id
                        WHERE s.slot_id = %s
                        FOR UPDATE OF s;
                        """,
                        (slot_id,),
                    ).fetchone()

                    if not slot:
                        continue

                    if slot["slot_date"] != target_date:
                        continue

                    if slot["slot_status"] == "BLOCKED":
                        continue

                    if not slot["is_active"]:
                        continue

                    if not self._has_skill(
                        slot["skills"],
                        waiting["appliance"],
                    ):
                        continue

                    if not self._fits_working_hours(
                        slot["start_time"],
                        slot["end_time"],
                        slot["working_hours"],
                    ):
                        continue

                    # Only enforce area matching when a verified area was
                    # supplied. The current mock customer data has no area.
                    if service_area:
                        technician_areas = {
                            area.strip().casefold()
                            for area in slot["service_areas"]
                        }
                        if service_area.strip().casefold() not in technician_areas:
                            continue

                    occupied = cursor.execute(
                        """
                        SELECT 1
                        FROM visits
                        WHERE original_slot_id = %s
                          AND status = ANY(%s)
                        LIMIT 1;
                        """,
                        (slot_id, list(ACTIVE_VISIT_STATUSES)),
                    ).fetchone()

                    if occupied:
                        continue

                    # A cancelled visit may have left the slot marked BOOKED.
                    # The active-visit check above is authoritative here.
                    visit_id = f"WP{uuid4().hex[:18]}"

                    proposal = cursor.execute(
                        """
                        INSERT INTO visits (
                            visit_id,
                            customer_id,
                            appliance,
                            service_date,
                            original_slot_id,
                            source_waiting_id,
                            status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s,
                                'PROPOSED_PENDING_ACCEPTANCE')
                        RETURNING
                            visit_id,
                            customer_id,
                            appliance,
                            service_date,
                            original_slot_id,
                            source_waiting_id,
                            status;
                        """,
                        (
                            visit_id,
                            waiting["customer_id"],
                            waiting["appliance"],
                            target_date,
                            slot_id,
                            waiting_id,
                        ),
                    ).fetchone()

                    cursor.execute(
                        """
                        UPDATE waiting_list
                        SET status = 'PROPOSED'
                        WHERE waiting_id = %s;
                        """,
                        (waiting_id,),
                    )

                    cursor.execute(
                        """
                        UPDATE slots
                        SET status = 'BOOKED'
                        WHERE slot_id = %s;
                        """,
                        (slot_id,),
                    )

                    return {
                        "success": True,
                        "reason": "PROPOSAL_CREATED",
                        "proposal": proposal,
                        "technician_id": slot["technician_id"],
                        "start_time": slot["start_time"],
                        "end_time": slot["end_time"],
                    }

                return {
                    "success": False,
                    "reason": "NO_ELIGIBLE_PREFERRED_SLOT",
                }

    def accept_proposal(self, visit_id: str) -> dict[str, Any]:
        """Confirm a pending proposal and create its final schedule entry."""
        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                visit = cursor.execute(
                    """
                    SELECT
                        v.visit_id,
                        v.customer_id,
                        v.appliance,
                        v.service_date,
                        v.original_slot_id,
                        v.source_waiting_id,
                        v.status,
                        s.technician_id
                    FROM visits v
                    JOIN slots s
                        ON s.slot_id = v.original_slot_id
                    WHERE v.visit_id = %s
                    FOR UPDATE OF v, s;
                    """,
                    (visit_id,),
                ).fetchone()

                if not visit:
                    return {"success": False, "reason": "VISIT_NOT_FOUND"}

                if visit["status"] != "PROPOSED_PENDING_ACCEPTANCE":
                    return {
                        "success": False,
                        "reason": f"VISIT_STATUS_{visit['status']}",
                    }

                cursor.execute(
                    """
                    INSERT INTO final_schedule (
                        visit_id,
                        slot_id,
                        technician_id,
                        schedule_status,
                        assignment_reason
                    )
                    VALUES (%s, %s, %s, 'CONFIRMED',
                            'Waiting-list proposal accepted by customer.');
                    """,
                    (
                        visit["visit_id"],
                        visit["original_slot_id"],
                        visit["technician_id"],
                    ),
                )

                cursor.execute(
                    """
                    UPDATE visits
                    SET status = 'CONFIRMED',
                        updated_at = NOW()
                    WHERE visit_id = %s;
                    """,
                    (visit_id,),
                )

                if visit["source_waiting_id"]:
                    cursor.execute(
                        """
                        UPDATE waiting_list
                        SET status = 'ASSIGNED'
                        WHERE waiting_id = %s;
                        """,
                        (visit["source_waiting_id"],),
                    )

                return {
                    "success": True,
                    "reason": "PROPOSAL_ACCEPTED",
                    "visit_id": visit_id,
                    "slot_id": visit["original_slot_id"],
                    "technician_id": visit["technician_id"],
                }

    def decline_proposal(
        self,
        visit_id: str,
        return_to_waiting_list: bool = True,
    ) -> dict[str, Any]:
        """Decline a proposal and release its slot if no active visit occupies it."""
        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                visit = cursor.execute(
                    """
                    SELECT
                        visit_id,
                        original_slot_id,
                        source_waiting_id,
                        status
                    FROM visits
                    WHERE visit_id = %s
                    FOR UPDATE;
                    """,
                    (visit_id,),
                ).fetchone()

                if not visit:
                    return {"success": False, "reason": "VISIT_NOT_FOUND"}

                if visit["status"] != "PROPOSED_PENDING_ACCEPTANCE":
                    return {
                        "success": False,
                        "reason": f"VISIT_STATUS_{visit['status']}",
                    }

                cursor.execute(
                    """
                    UPDATE visits
                    SET status = 'CANCELLED',
                        updated_at = NOW()
                    WHERE visit_id = %s;
                    """,
                    (visit_id,),
                )

                if visit["source_waiting_id"]:
                    new_waiting_status = (
                        "WAITING" if return_to_waiting_list else "CANCELLED"
                    )
                    cursor.execute(
                        """
                        UPDATE waiting_list
                        SET status = %s
                        WHERE waiting_id = %s;
                        """,
                        (new_waiting_status, visit["source_waiting_id"]),
                    )

                still_occupied = cursor.execute(
                    """
                    SELECT 1
                    FROM visits
                    WHERE original_slot_id = %s
                      AND status = ANY(%s)
                    LIMIT 1;
                    """,
                    (
                        visit["original_slot_id"],
                        list(ACTIVE_VISIT_STATUSES),
                    ),
                ).fetchone()

                if not still_occupied:
                    cursor.execute(
                        """
                        UPDATE slots
                        SET status = 'AVAILABLE'
                        WHERE slot_id = %s
                          AND status != 'BLOCKED';
                        """,
                        (visit["original_slot_id"],),
                    )

                return {
                    "success": True,
                    "reason": "PROPOSAL_DECLINED",
                    "visit_id": visit_id,
                }

    def cancel_visit(self, visit_id: str) -> dict[str, Any]:
        """Cancel a visit and release its slot when no other active visit uses it."""
        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                visit = cursor.execute(
                    """
                    SELECT visit_id, original_slot_id, status
                    FROM visits
                    WHERE visit_id = %s
                    FOR UPDATE;
                    """,
                    (visit_id,),
                ).fetchone()

                if not visit:
                    return {"success": False, "reason": "VISIT_NOT_FOUND"}

                if visit["status"] == "CANCELLED":
                    return {"success": True, "reason": "ALREADY_CANCELLED"}

                cursor.execute(
                    """
                    UPDATE visits
                    SET status = 'CANCELLED',
                        updated_at = NOW()
                    WHERE visit_id = %s;
                    """,
                    (visit_id,),
                )

                cursor.execute(
                    """
                    UPDATE final_schedule
                    SET schedule_status = 'CANCELLED'
                    WHERE visit_id = %s
                      AND schedule_status = 'CONFIRMED';
                    """,
                    (visit_id,),
                )

                still_occupied = cursor.execute(
                    """
                    SELECT 1
                    FROM visits
                    WHERE original_slot_id = %s
                      AND status = ANY(%s)
                    LIMIT 1;
                    """,
                    (
                        visit["original_slot_id"],
                        list(ACTIVE_VISIT_STATUSES),
                    ),
                ).fetchone()

                if not still_occupied:
                    cursor.execute(
                        """
                        UPDATE slots
                        SET status = 'AVAILABLE'
                        WHERE slot_id = %s
                          AND status != 'BLOCKED';
                        """,
                        (visit["original_slot_id"],),
                    )

                return {
                    "success": True,
                    "reason": "VISIT_CANCELLED",
                    "visit_id": visit_id,
                    "released_slot_id": visit["original_slot_id"],
                }

    def save_call_response(
        self,
        visit_id: str,
        customer_id: str,
        attempt_number: int,
        raw_response: str | None,
        response_type: str,
        agent_message: str,
    ) -> None:
        """Persist a calling-agent outcome, including invalid input and no answer."""
        allowed_types = {
            "CONFIRMED",
            "CANCELLED",
            "RESCHEDULE_REQUESTED",
            "NO_ANSWER",
            "OPT_OUT",
            "INVALID_INPUT",
        }

        if response_type not in allowed_types:
            raise ValueError(f"Unsupported call response type: {response_type}")

        if attempt_number < 1:
            raise ValueError("attempt_number must be greater than zero")

        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO call_responses (
                    visit_id,
                    customer_id,
                    attempt_number,
                    raw_response,
                    response_type,
                    agent_message
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (visit_id, attempt_number)
                DO UPDATE SET
                    raw_response = EXCLUDED.raw_response,
                    response_type = EXCLUDED.response_type,
                    agent_message = EXCLUDED.agent_message;
                """,
                (
                    visit_id,
                    customer_id,
                    attempt_number,
                    raw_response,
                    response_type,
                    agent_message,
                ),
            )

    def confirm_visit(self, visit_id: str) -> dict[str, Any]:
        """Confirm an existing booking and add it to the final schedule."""
        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                visit = cursor.execute(
                    """
                    SELECT v.visit_id, v.original_slot_id, v.status,
                           s.technician_id
                    FROM visits v
                    JOIN slots s ON s.slot_id = v.original_slot_id
                    WHERE v.visit_id = %s
                    FOR UPDATE OF v, s;
                    """,
                    (visit_id,),
                ).fetchone()

                if not visit:
                    return {"success": False, "reason": "VISIT_NOT_FOUND"}

                if visit["status"] == "CONFIRMED":
                    return {"success": True, "reason": "ALREADY_CONFIRMED"}

                if visit["status"] != "BOOKED":
                    return {
                        "success": False,
                        "reason": f"VISIT_STATUS_{visit['status']}",
                    }

                cursor.execute(
                    """
                    UPDATE visits
                    SET status = 'CONFIRMED', updated_at = NOW()
                    WHERE visit_id = %s;
                    """,
                    (visit_id,),
                )

                cursor.execute(
                    """
                    INSERT INTO final_schedule (
                        visit_id, slot_id, technician_id,
                        schedule_status, assignment_reason
                    )
                    VALUES (%s, %s, %s, 'CONFIRMED',
                            'Existing appointment confirmed by customer.')
                    ON CONFLICT (visit_id) DO UPDATE
                    SET schedule_status = 'CONFIRMED';
                    """,
                    (
                        visit_id,
                        visit["original_slot_id"],
                        visit["technician_id"],
                    ),
                )

                return {"success": True, "reason": "VISIT_CONFIRMED"}

    def set_call_consent(
        self,
        customer_id: str,
        consent: bool,
    ) -> dict[str, Any]:
        """Update a customer's permission to receive automated calls."""
        with self._connect() as connection:
            result = connection.execute(
                """
                UPDATE customers
                SET call_consent = %s
                WHERE customer_id = %s
                RETURNING customer_id, call_consent;
                """,
                (consent, customer_id),
            ).fetchone()

            if not result:
                return {"success": False, "reason": "CUSTOMER_NOT_FOUND"}

            return {
                "success": True,
                "customer_id": result["customer_id"],
                "call_consent": result["call_consent"],
            }

    

    def mark_reschedule_requested(self, visit_id: str) -> dict[str, Any]:
        """Record a reschedule request without releasing the original booking."""
        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                visit = cursor.execute(
                    """
                    SELECT visit_id, original_slot_id, status
                    FROM visits
                    WHERE visit_id = %s
                    FOR UPDATE;
                    """,
                    (visit_id,),
                ).fetchone()

                if not visit:
                    return {"success": False, "reason": "VISIT_NOT_FOUND"}

                # Idempotency: a repeated request must not alter the booking.
                if visit["status"] == "RESCHEDULE_REQUESTED":
                    return {
                        "success": True,
                        "reason": "RESCHEDULE_ALREADY_REQUESTED",
                        "retained_slot_id": visit["original_slot_id"],
                    }

                if visit["status"] not in ("BOOKED", "CONFIRMED"):
                    return {
                        "success": False,
                        "reason": f"VISIT_STATUS_{visit['status']}",
                    }

                cursor.execute(
                    """
                    UPDATE visits
                    SET status = 'RESCHEDULE_REQUESTED',
                        updated_at = NOW()
                    WHERE visit_id = %s;
                    """,
                    (visit_id,),
                )

                # Deliberately preserve final_schedule and the original slot.
                # The booking is transferred only after customer acceptance.

                return {
                    "success": True,
                    "reason": "RESCHEDULE_REQUESTED",
                    "retained_slot_id": visit["original_slot_id"],
                }


    def find_reschedule_options(
        self,
        visit_id: str,
        service_area: str | None = None,
        limit: int = 3,
    ) -> dict[str, Any]:
        """Find eligible alternative slots without reserving them."""

        if limit < 1:
            return {"success": False, "reason": "INVALID_LIMIT"}

        with self._connect() as connection:
            visit = connection.execute(
                """
                SELECT
                    visit_id,
                    appliance,
                    service_date,
                    original_slot_id,
                    status
                FROM visits
                WHERE visit_id = %s;
                """,
                (visit_id,),
            ).fetchone()

            if not visit:
                return {"success": False, "reason": "VISIT_NOT_FOUND"}

            if visit["status"] != "RESCHEDULE_REQUESTED":
                return {
                    "success": False,
                    "reason": f"VISIT_STATUS_{visit['status']}",
                }

            rows = connection.execute(
                """
                SELECT
                    s.slot_id,
                    s.technician_id,
                    t.name AS technician_name,
                    s.slot_date,
                    s.start_time,
                    s.end_time,
                    s.status AS slot_status,
                    t.skills,
                    t.service_areas,
                    t.working_hours,
                    t.is_active
                FROM slots s
                JOIN technicians t
                    ON t.technician_id = s.technician_id
                WHERE s.slot_date = %s
                  AND s.slot_id <> %s
                  AND s.status <> 'BLOCKED'
                  AND t.is_active = TRUE
                  AND NOT EXISTS (
                      SELECT 1
                      FROM visits v
                      WHERE v.original_slot_id = s.slot_id
                        AND v.status = ANY(%s)
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM final_schedule fs
                      WHERE fs.slot_id = s.slot_id
                        AND fs.schedule_status IN ('CONFIRMED', 'COMPLETED')
                  )
                ORDER BY s.start_time, s.slot_id;
                """,
                (
                    visit["service_date"],
                    visit["original_slot_id"],
                    list(ACTIVE_VISIT_STATUSES),
                ),
            ).fetchall()

            options = []

            for slot in rows:
                if not self._has_skill(slot["skills"], visit["appliance"]):
                    continue

                if not self._fits_working_hours(
                    slot["start_time"],
                    slot["end_time"],
                    slot["working_hours"],
                ):
                    continue

                if service_area:
                    technician_areas = {
                        area.strip().casefold()
                        for area in slot["service_areas"]
                    }
                    if service_area.strip().casefold() not in technician_areas:
                        continue

                options.append({
                    "slot_id": slot["slot_id"],
                    "technician_id": slot["technician_id"],
                    "technician_name": slot["technician_name"],
                    "service_date": slot["slot_date"].isoformat(),
                    "start_time": slot["start_time"].isoformat(),
                    "end_time": slot["end_time"].isoformat(),
                })

                if len(options) >= limit:
                    break

            return {
                "success": True,
                "reason": (
                    "ALTERNATIVES_FOUND" if options
                    else "NO_ELIGIBLE_ALTERNATIVES"
                ),
                "visit_id": visit_id,
                "original_slot_id": visit["original_slot_id"],
                "options": options,
            }


    def accept_reschedule(
        self,
        visit_id: str,
        new_slot_id: str,
        service_area: str | None = None,
    ) -> dict[str, Any]:
        """Atomically move an existing booking after customer acceptance."""
        with self._connect() as connection:
            with connection.transaction():
                cursor = connection.cursor()

                visit = cursor.execute(
                    """
                    SELECT
                        visit_id,
                        appliance,
                        service_date,
                        original_slot_id,
                        status
                    FROM visits
                    WHERE visit_id = %s
                    FOR UPDATE;
                    """,
                    (visit_id,),
                ).fetchone()

                if not visit:
                    return {"success": False, "reason": "VISIT_NOT_FOUND"}

                old_slot_id = visit["original_slot_id"]

                # Safe retry: the same accepted destination is idempotent.
                if visit["status"] == "CONFIRMED" and old_slot_id == new_slot_id:
                    return {
                        "success": True,
                        "reason": "RESCHEDULE_ALREADY_ACCEPTED",
                        "visit_id": visit_id,
                        "slot_id": new_slot_id,
                    }

                if visit["status"] != "RESCHEDULE_REQUESTED":
                    return {
                        "success": False,
                        "reason": f"VISIT_STATUS_{visit['status']}",
                    }

                if new_slot_id == old_slot_id:
                    return {
                        "success": False,
                        "reason": "SAME_AS_ORIGINAL_SLOT",
                    }

                # Lock the candidate slot so concurrent acceptances serialize.
                slot = cursor.execute(
                    """
                    SELECT
                        s.slot_id,
                        s.technician_id,
                        s.slot_date,
                        s.start_time,
                        s.end_time,
                        s.status AS slot_status,
                        t.skills,
                        t.service_areas,
                        t.working_hours,
                        t.is_active
                    FROM slots s
                    JOIN technicians t
                        ON t.technician_id = s.technician_id
                    WHERE s.slot_id = %s
                    FOR UPDATE OF s;
                    """,
                    (new_slot_id,),
                ).fetchone()

                if not slot:
                    return {"success": False, "reason": "SLOT_NOT_FOUND"}

                if slot["slot_date"] != visit["service_date"]:
                    return {"success": False, "reason": "SLOT_DATE_MISMATCH"}

                if slot["slot_status"] == "BLOCKED":
                    return {"success": False, "reason": "SLOT_BLOCKED"}

                if not slot["is_active"]:
                    return {"success": False, "reason": "TECHNICIAN_INACTIVE"}

                if not self._has_skill(slot["skills"], visit["appliance"]):
                    return {"success": False, "reason": "TECHNICIAN_SKILL_MISMATCH"}

                if not self._fits_working_hours(
                    slot["start_time"],
                    slot["end_time"],
                    slot["working_hours"],
                ):
                    return {"success": False, "reason": "OUTSIDE_WORKING_HOURS"}

                if service_area:
                    technician_areas = {
                        area.strip().casefold()
                        for area in slot["service_areas"]
                    }
                    if service_area.strip().casefold() not in technician_areas:
                        return {"success": False, "reason": "SERVICE_AREA_MISMATCH"}

                occupied_visit = cursor.execute(
                    """
                    SELECT 1
                    FROM visits
                    WHERE original_slot_id = %s
                      AND visit_id <> %s
                      AND status = ANY(%s)
                    LIMIT 1;
                    """,
                    (new_slot_id, visit_id, list(ACTIVE_VISIT_STATUSES)),
                ).fetchone()

                occupied_schedule = cursor.execute(
                    """
                    SELECT 1
                    FROM final_schedule
                    WHERE slot_id = %s
                      AND visit_id <> %s
                      AND schedule_status IN ('CONFIRMED', 'COMPLETED')
                    LIMIT 1;
                    """,
                    (new_slot_id, visit_id),
                ).fetchone()

                if occupied_visit or occupied_schedule:
                    return {"success": False, "reason": "SLOT_NO_LONGER_AVAILABLE"}

                # Move the visit first. The active-slot unique index provides
                # a final database-level guard against concurrent double-booking.
                cursor.execute(
                    """
                    UPDATE visits
                    SET original_slot_id = %s,
                        status = 'CONFIRMED',
                        updated_at = NOW()
                    WHERE visit_id = %s;
                    """,
                    (new_slot_id, visit_id),
                )

                # Existing confirmed appointments have a schedule row; an
                # originally BOOKED visit may not. Handle both cases.
                schedule = cursor.execute(
                    """
                    SELECT schedule_id
                    FROM final_schedule
                    WHERE visit_id = %s
                    FOR UPDATE;
                    """,
                    (visit_id,),
                ).fetchone()

                if schedule:
                    cursor.execute(
                        """
                        UPDATE final_schedule
                        SET slot_id = %s,
                            technician_id = %s,
                            schedule_status = 'CONFIRMED',
                            assignment_reason = %s
                        WHERE visit_id = %s;
                        """,
                        (
                            new_slot_id,
                            slot["technician_id"],
                            "Customer accepted an alternative appointment slot.",
                            visit_id,
                        ),
                    )
                else:
                    cursor.execute(
                        """
                        INSERT INTO final_schedule (
                            visit_id,
                            slot_id,
                            technician_id,
                            schedule_status,
                            assignment_reason
                        )
                        VALUES (%s, %s, %s, 'CONFIRMED', %s);
                        """,
                        (
                            visit_id,
                            new_slot_id,
                            slot["technician_id"],
                            "Customer accepted an alternative appointment slot.",
                        ),
                    )

                cursor.execute(
                    """
                    UPDATE slots
                    SET status = 'BOOKED'
                    WHERE slot_id = %s;
                    """,
                    (new_slot_id,),
                )

                # Release the old slot only after the visit and schedule have
                # been moved, and only if no other active record uses it.
                old_visit_occupancy = cursor.execute(
                    """
                    SELECT 1
                    FROM visits
                    WHERE original_slot_id = %s
                      AND status = ANY(%s)
                    LIMIT 1;
                    """,
                    (old_slot_id, list(ACTIVE_VISIT_STATUSES)),
                ).fetchone()

                old_schedule_occupancy = cursor.execute(
                    """
                    SELECT 1
                    FROM final_schedule
                    WHERE slot_id = %s
                      AND schedule_status IN ('CONFIRMED', 'COMPLETED')
                    LIMIT 1;
                    """,
                    (old_slot_id,),
                ).fetchone()

                if not old_visit_occupancy and not old_schedule_occupancy:
                    cursor.execute(
                        """
                        UPDATE slots
                        SET status = 'AVAILABLE'
                        WHERE slot_id = %s
                          AND status <> 'BLOCKED';
                        """,
                        (old_slot_id,),
                    )

                return {
                    "success": True,
                    "reason": "RESCHEDULE_ACCEPTED",
                    "visit_id": visit_id,
                    "old_slot_id": old_slot_id,
                    "new_slot_id": new_slot_id,
                    "technician_id": slot["technician_id"],
                }
if __name__ == "__main__":
    store = PostgresStore()
    print("PostgreSQL repository connection test:")
    print(store.get_waiting_list_candidates())
