
-- ============================================================
-- RepairOS PostgreSQL Database Schema
-- Database: repairos_db
-- ============================================================

-- 1. CUSTOMERS
CREATE TABLE IF NOT EXISTS customers (
    customer_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    phone VARCHAR(20) NOT NULL UNIQUE,
    language VARCHAR(20) NOT NULL
        CHECK (language IN ('en', 'hi', 'hinglish')),
    call_consent BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- 2. TECHNICIANS
CREATE TABLE IF NOT EXISTS technicians (
    technician_id VARCHAR(20) PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    skills TEXT[] NOT NULL,
    service_areas TEXT[] NOT NULL,
    working_hours TEXT[] NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- 3. SLOTS
CREATE TABLE IF NOT EXISTS slots (
    slot_id VARCHAR(30) PRIMARY KEY,
    technician_id VARCHAR(20) NOT NULL
        REFERENCES technicians(technician_id),
    slot_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'AVAILABLE'
        CHECK (status IN ('AVAILABLE', 'BOOKED', 'BLOCKED')),

    CHECK (end_time > start_time),

    UNIQUE (technician_id, slot_date, start_time)
);


-- 4. VISITS
CREATE TABLE IF NOT EXISTS visits (
    visit_id VARCHAR(20) PRIMARY KEY,
    customer_id VARCHAR(20) NOT NULL
        REFERENCES customers(customer_id),
    appliance VARCHAR(100) NOT NULL,
    service_date DATE NOT NULL,
    original_slot_id VARCHAR(30)
        REFERENCES slots(slot_id),
    status VARCHAR(30) NOT NULL DEFAULT 'BOOKED'
        CHECK (
            status IN (
                'BOOKED',
                'CONFIRMED',
                'CANCELLED',
                'RESCHEDULE_REQUESTED',
                'HUMAN_REVIEW',
                'PROPOSED_PENDING_ACCEPTANCE',
                'COMPLETED'
            )
        ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- Prevent multiple active visits from occupying one slot.
CREATE UNIQUE INDEX IF NOT EXISTS
    idx_visits_unique_active_slot
ON visits(original_slot_id)
WHERE original_slot_id IS NOT NULL
  AND status IN (
      'BOOKED',
      'CONFIRMED',
      'HUMAN_REVIEW',
      'PROPOSED_PENDING_ACCEPTANCE'
  );


-- 5. WAITING LIST
CREATE TABLE IF NOT EXISTS waiting_list (
    waiting_id VARCHAR(20) PRIMARY KEY,
    customer_id VARCHAR(20) NOT NULL
        REFERENCES customers(customer_id),
    appliance VARCHAR(100) NOT NULL,
    priority INTEGER NOT NULL CHECK (priority > 0),
    status VARCHAR(20) NOT NULL DEFAULT 'WAITING'
        CHECK (
            status IN (
                'WAITING',
                'PROPOSED',
                'ACCEPTED',
                'ASSIGNED',
                'CANCELLED'
            )
        ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- Each waiting-list customer can have multiple preferred slots.
CREATE TABLE IF NOT EXISTS waiting_list_preferences (
    waiting_id VARCHAR(20) NOT NULL
        REFERENCES waiting_list(waiting_id) ON DELETE CASCADE,
    slot_id VARCHAR(30) NOT NULL
        REFERENCES slots(slot_id),
    preference_order INTEGER NOT NULL CHECK (preference_order > 0),

    PRIMARY KEY (waiting_id, slot_id),
    UNIQUE (waiting_id, preference_order)
);


-- 6. CALL RESPONSES
CREATE TABLE IF NOT EXISTS call_responses (
    response_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    visit_id VARCHAR(20) NOT NULL
        REFERENCES visits(visit_id),
    customer_id VARCHAR(20) NOT NULL
        REFERENCES customers(customer_id),
    attempt_number INTEGER NOT NULL CHECK (attempt_number > 0),

    raw_response TEXT,
    response_type VARCHAR(30) NOT NULL
        CHECK (
            response_type IN (
                'CONFIRMED',
                'CANCELLED',
                'RESCHEDULE_REQUESTED',
                'NO_ANSWER',
                'OPT_OUT',
                'INVALID_INPUT'
            )
        ),

    agent_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (visit_id, attempt_number)
);


-- 7. FINAL SCHEDULE
CREATE TABLE IF NOT EXISTS final_schedule (
    schedule_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    visit_id VARCHAR(20) NOT NULL UNIQUE
        REFERENCES visits(visit_id),
    slot_id VARCHAR(30) NOT NULL
        REFERENCES slots(slot_id),
    technician_id VARCHAR(20) NOT NULL
        REFERENCES technicians(technician_id),
    schedule_status VARCHAR(20) NOT NULL DEFAULT 'CONFIRMED'
        CHECK (
            schedule_status IN (
                'CONFIRMED',
                'CANCELLED',
                'COMPLETED'
            )
        ),
    assignment_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- A slot can only have one active final assignment.
CREATE UNIQUE INDEX IF NOT EXISTS
    idx_final_schedule_unique_active_slot
ON final_schedule(slot_id)
WHERE schedule_status IN ('CONFIRMED', 'COMPLETED');


-- 8. PERFORMANCE INDEXES
CREATE INDEX IF NOT EXISTS idx_visits_customer
    ON visits(customer_id);

CREATE INDEX IF NOT EXISTS idx_visits_service_date
    ON visits(service_date);

CREATE INDEX IF NOT EXISTS idx_waiting_list_priority
    ON waiting_list(priority)
    WHERE status = 'WAITING';

CREATE INDEX IF NOT EXISTS idx_slots_date_status
    ON slots(slot_date, status);

CREATE INDEX IF NOT EXISTS idx_call_responses_visit
    ON call_responses(visit_id);

CREATE INDEX IF NOT EXISTS idx_final_schedule_technician
    ON final_schedule(technician_id);

CREATE UNIQUE INDEX IF NOT EXISTS
    idx_visits_unique_active_slot
ON visits(original_slot_id)
WHERE original_slot_id IS NOT NULL
  AND status IN (
      'BOOKED',
      'CONFIRMED',
      'RESCHEDULE_REQUESTED',
      'HUMAN_REVIEW',
      'PROPOSED_PENDING_ACCEPTANCE'
  );
