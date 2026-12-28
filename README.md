
# RepairOS – Autonomous Service Operations Agent

RepairOS is an AI-powered repair appointment management system that simulates customer calls, collects repair information, answers service-related questions, and coordinates technician scheduling.

Built with Python, LangGraph, LangChain, PostgreSQL, MongoDB, and a Retrieval-Augmented Generation (RAG) pipeline.

> **Assignment scope:** This project uses mock customer and appointment data. Phone interactions are simulated; no real calls are placed.

---

## Key Features

- **Calling Agent:** Processes simulated customer responses to confirm, cancel, or reschedule appointments.
- **Intent Detection Agent:** Separates repair-related information from customer questions, including mixed messages.
- **Detail Collection Agent:** Extracts appliance, issue description, landmark, preferred time, urgency, and other structured details.
- **Bilingual Processing:** Supports Hindi, English, and mixed-language customer messages.
- **RAG Question Answering:** Retrieves information from the service knowledge base and answers supported questions.
- **Decision Agent:** Determines whether to schedule, request clarification, or escalate to human review.
- **Human-in-the-Loop:** Escalates safety concerns, uncertain cases, and unsupported questions.
- **Technician Scheduling:** Matches appointments with eligible technicians and available slots.
- **Rescheduling:** Offers eligible alternatives and validates slot availability before accepting a change.
- **Persistence:** Uses PostgreSQL for structured operational data and MongoDB for interaction records.

---

## Architecture

RepairOS uses LangGraph to coordinate multiple agents through a shared workflow state and conditional routing.

![RepairOS Workflow](docs/workflow_diagram.png)

### Agent Responsibilities

| Component | Responsibility |
|---|---|
| Calling Agent | Processes confirmation, cancellation, rescheduling, invalid input, and no-answer cases |
| Intent Detection | Separates repair details and customer questions |
| Detail Collection | Extracts and validates structured repair information |
| RAG Agent | Answers questions using retrieved knowledge-base information |
| Decision Agent | Selects scheduling, clarification, or human escalation |
| Scheduling Engine | Matches technicians and prevents conflicting slot assignments |
| Human Review | Handles safety concerns and uncertain cases |

### Workflow

1. Process the simulated customer call response.
2. Classify the customer's message and separate repair details from questions.
3. Extract and validate repair information.
4. Escalate safety concerns or request missing information.
5. Answer supported customer questions through RAG.
6. Evaluate the case using the Decision Agent.
7. Assign an eligible technician and appointment slot.
8. Complete the appointment or route the case for human intervention.

---

## Technology Stack

| Area | Technologies |
|---|---|
| Language | Python |
| Agent Orchestration | LangGraph |
| LLM Framework | LangChain |
| Data Validation | Pydantic |
| Vector Retrieval | FAISS |
| Operational Database | PostgreSQL |
| Interaction Storage | MongoDB |
| Testing | Pytest |
| Observability | LangSmith configuration |

---

## Database Architecture

### PostgreSQL – Structured Operational Data

Stores relational information such as:

- Customers
- Technicians
- Visits and appointments
- Technician availability
- Appointment assignments
- Rescheduling operations

Transactional updates and availability validation help prevent double booking.

### MongoDB – Interaction and Workflow Data

Stores flexible documents such as:

- Call transcripts
- Customer messages
- Extracted repair details
- Agent outputs
- Workflow records
- Human escalation information

This separation keeps transactional scheduling data distinct from conversational records.

---

## Project Structure

```text
repairos_starter/
│
├── data/
│   ├── customers.json
│   ├── visits.json
│   ├── technicians.json
│   ├── slots.json
│   └── training_examples.jsonl
│
├── docs/
│   ├── integration_design.md
│   └── workflow_diagram.png
│
├── src/
│   └── repairos/
│       ├── agents/
│       │   ├── calling.py
│       │   ├── detail_collection.py
│       │   ├── decision.py
│       │   └── intent_detection.py
│       │
│       ├── rag/
│       │   ├── answer_generator.py
│       │   └── knowledge_base.py
│       │
│       ├── repositories/
│       │   ├── mongo_store.py
│       │   └── postgres_store.py
│       │
│       ├── workflows/
│       │   └── customer_workflow.py
│       │
│       ├── schemas.py
│       ├── state.py
│       ├── load_data.py
│       ├── demo_full_workflow.py
│       ├── demo_rag_workflow.py
│       └── demo_reschedule_workflow.py
│
├── tests/
│   ├── test_calling_agent.py
│   ├── test_decision_agent.py
│   ├── test_detail_collection.py
│   ├── test_intent_detection.py
│   ├── test_mixed_message_workflow.py
│   ├── test_mock_data.py
│   ├── test_rag_workflow.py
│   ├── test_reschedule_workflow.py
│   ├── test_rescheduling.py
│   └── test_scheduling.py
│
├── .env.example
├── .gitignore
├── pyproject.toml
├── requirements.txt
└── README.md
```

---

## Getting Started

### Prerequisites

- Python 3.11 or later
- PostgreSQL
- MongoDB
- Required LLM API credentials for live agent execution

### 1. Clone the Repository

```bash
git clone <YOUR_REPOSITORY_URL>
cd repairos_starter
```

### 2. Create a Virtual Environment

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
```

### 3. Install Dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install -e .
```

### 4. Configure Environment Variables

Create a local `.env` file:

```powershell
Copy-Item .env.example .env
```

Configure the required database connection strings and LLM credentials according to the environment variables used by the application.

LangSmith configuration is available in `.env.example`. Tracing must be enabled and valid credentials supplied before traces can be captured.

**Do not commit `.env` or expose API keys.**

### 5. Run the Tests

From the project root:

```powershell
pytest -v
```

---

## Demo Workflows

The repository includes demonstration scripts:

- `src/repairos/demo_full_workflow.py` – Customer workflow demonstration.
- `src/repairos/demo_rag_workflow.py` – Knowledge-base question-answering demonstration.
- `src/repairos/demo_reschedule_workflow.py` – Appointment rescheduling demonstration.

Run these only after configuring the required services and reviewing whether the selected demo changes persistent appointment data.

---

## Test Coverage

The current automated test suite contains **44 passing tests**.

| Test Area | Tests |
|---|---:|
| Calling Agent | 7 |
| Decision Agent | 6 |
| Detail Collection | 5 |
| Intent Detection | 3 |
| Mixed Message Workflow | 1 |
| Mock Data Validation | 1 |
| RAG Workflow | 3 |
| Rescheduling Workflow | 8 |
| Rescheduling Logic | 5 |
| Scheduling | 5 |
| **Total** | **44** |

Run the complete suite:

```powershell
pytest -v
```

The tests cover confirmation, cancellation, rescheduling, invalid input, no answer, safety escalation, bilingual detail extraction, RAG routing, clarification, technician eligibility, and double-booking prevention.

---

## Evaluation Examples

`data/training_examples.jsonl` contains 10 bilingual input/output examples.

The examples cover:

- Normal repair requests
- Hindi and English messages
- Mixed-language messages
- Missing information
- Safety-related cases
- Human escalation

These examples provide structured evaluation scenarios; they are not used to fine-tune an LLM.

---

## Integration Design

See [`docs/integration_design.md`](docs/integration_design.md) for the proposed integration architecture, database responsibilities, scheduling safeguards, human-in-the-loop design, and production integration considerations.

---

## Limitations

- Customer calls are simulated; no telephony provider is connected.
- Customer and appointment data are mock data.
- Production deployment would require secured infrastructure, provider credentials, monitoring, and operational validation.
- LLM outputs require validation before they can trigger operational changes.
- LangSmith tracing requires separate configuration and verification.

---

## Future Improvements

- Integrate a telephony provider for real outbound calls.
- Add speech-to-text and text-to-speech support.
- Build a service operations dashboard.
- Add production-grade monitoring and LangSmith trace evaluation.
- Expand automated tests for concurrent scheduling and failure recovery.
- Add authentication, role-based access, and deployment infrastructure.

---

## Project Status

The core RepairOS workflow, RAG integration, scheduling, rescheduling, persistence components, and automated tests have been implemented.

**Latest test result: 44 passed.**
