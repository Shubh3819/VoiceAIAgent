
# RepairOS – Integration Design

## 1. Overview

RepairOS is an autonomous service operations system designed to confirm repair appointments, collect customer information, answer common questions, and coordinate technician scheduling.

The system uses a multi-agent architecture built with LangGraph and LangChain. It operates on mock customer and appointment data for this assignment.

## 2. High-Level Architecture

The system consists of the following components:

1. Calling Agent
2. Intent Detection Agent
3. Detail Collection Agent
4. RAG Question Answering Agent
5. Decision Agent
6. Scheduling Engine
7. Human Review and Escalation

LangGraph manages the shared workflow state, conditional routing, and agent execution.

## 3. Agent Responsibilities

### Calling Agent

- Simulates an outbound customer call.
- Presents three choices:
  - Press 1 to confirm.
  - Press 2 to cancel.
  - Press 3 to reschedule.
- Records confirmations, cancellations, rescheduling requests, invalid inputs, and unanswered calls.
- Stores call outcomes and transcripts.

### Intent Detection Agent

- Separates repair-related information from general customer questions.
- Identifies preferred appointment times.
- Supports mixed messages containing both repair details and questions.

### Detail Collection Agent

- Extracts structured information from customer messages.
- Collects appliance type, issue description, landmark, and preferred time.
- Supports English, Hindi, and mixed-language messages.
- Identifies missing information and safety-related concerns.
- Routes incomplete or unsafe cases for clarification or human review.

### RAG Agent

- Retrieves relevant information from the service knowledge base.
- Answers supported questions about service charges and policies.
- Provides source references for retrieved information.
- Escalates unsupported questions rather than generating unverified answers.

### Decision Agent

- Evaluates repair details, urgency, and information completeness.
- Determines whether the case can proceed to scheduling.
- Routes urgent, unclear, or low-confidence cases to human review.
- Provides a reason for its decision.

### Scheduling Engine

- Matches visits with available technicians.
- Checks technician skills and availability.
- Allocates eligible slots.
- Uses transactional database operations to prevent double booking.
- Considers waiting-list customers when capacity becomes available.

## 4. Workflow and Routing

1. The Calling Agent records the customer's response.
2. The Intent Detection Agent separates repair information and questions.
3. The Detail Agent extracts structured repair information.
4. Safety concerns and incomplete details are routed to human review or clarification.
5. Customer questions are sent to the RAG Agent.
6. The Decision Agent determines the next action.
7. Eligible cases proceed to technician scheduling.
8. Uncertain or unsupported cases are escalated to a human operator.

## 5. Database Design

### PostgreSQL

PostgreSQL stores structured operational data:

- Customers
- Technicians
- Appointments
- Technician availability
- Appointment status
- Scheduling assignments
- Rescheduling operations

Transactional updates protect appointment consistency.

### MongoDB

MongoDB stores flexible interaction data:

- Call transcripts
- Customer messages
- Extracted repair details
- Agent outputs
- Workflow logs
- Human escalation records

This separation keeps transactional scheduling data distinct from conversational and semi-structured information.

## 6. Double-Booking Prevention

The scheduling system must prevent two visits from occupying the same technician slot.

The proposed safeguards are:

- Validate slot availability before assignment.
- Use database transactions for booking updates.
- Lock or conditionally update the selected slot.
- Enforce uniqueness constraints for active technician-slot assignments.
- Revalidate availability when accepting a rescheduling request.

If another booking claims a slot first, the transaction must fail safely and the customer must be offered another eligible slot.

## 7. Human-in-the-Loop Design

Human review is required when:

- A customer reports smoke, sparks, burning smells, or other safety concerns.
- Required repair information cannot be collected.
- The agent has low confidence.
- The knowledge base cannot support a customer question.
- Appointment confirmation or scheduling encounters a conflict.
- An unusual case requires manual judgment.

The system records the reason for escalation so an operator can continue the interaction.

## 8. Monitoring and Observability

LangSmith can be used to trace:

- Agent inputs and outputs.
- LangGraph execution paths.
- Tool and retrieval calls.
- Workflow errors.
- Human escalation decisions.

Two representative traces should be captured:

1. Successful confirmation and scheduling workflow.
2. Failed or uncertain workflow that recovers through clarification or human review.

## 9. Security and Reliability

- Use environment variables for credentials.
- Do not store secrets in source control.
- Validate customer input before processing.
- Avoid exposing sensitive customer information in logs.
- Use structured outputs for agent responses.
- Treat model output as untrusted until validated.
- Use safe failure paths when external services are unavailable.

## 10. Current Scope and Limitations

This assignment uses mock customer and appointment data.

The calling agent simulates customer responses rather than placing real phone calls. Production telephony, SMS delivery, and external service integrations would require additional providers and deployment configuration.

The architecture is designed to support these integrations without changing the core agent responsibilities.
