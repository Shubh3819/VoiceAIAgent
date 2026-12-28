# RepairOS architecture (initial design)

## Per-customer workflow
START → Calling Agent → conditional routing
- CONFIRMED / RESCHEDULE_REQUESTED → Detail Agent → Decision Agent
- CANCELLED → record cancellation and release original slot
- NO_ANSWER → record outcome and queue retry
- OPT_OUT → record opt-out and suppress future calls
- invalid / contradictory / urgent / unsupported → clarification or human handoff

## Batch workflow
Load 10 bookings → process customer workflows → collect outcomes → perform a single
conflict-safe scheduling pass → allocate eligible waiting-list customers → persist schedule.

## Responsibility boundary
- LLM: interpret customer language and extract structured information.
- RAG: answer only from approved FAQ/price-list evidence.
- Python business logic: validate, check availability, allocate slots and enforce rules.
- Human: review safety-critical, ambiguous and unsupported cases.

## Important invariant
A technician slot can be assigned to at most one visit. The database will enforce this
with a unique constraint, and the scheduling service will check availability inside a
transaction before committing an assignment.
