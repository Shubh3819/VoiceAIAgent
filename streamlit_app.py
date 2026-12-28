from __future__ import annotations

import json
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

# Make the src-layout package importable when Streamlit is launched from
# the repository root.
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

load_dotenv(ROOT / ".env")

from repairos.agents.calling import get_call_prompt, process_call_response
from repairos.scheduling import build_daily_schedule
from repairos.workflows import customer_workflow as workflow_module


st.set_page_config(
    page_title="RepairOS | Service Operations",
    page_icon="🛠️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.5rem; padding-bottom: 2rem;}
      [data-testid="stMetric"] {
        background: #111827; border: 1px solid #263244;
        padding: 14px 16px; border-radius: 12px;
      }
      .hero {
        padding: 22px 24px; border-radius: 16px;
        background: linear-gradient(120deg,#111827,#172554);
        border: 1px solid #334155; margin-bottom: 18px;
      }
      .hero h1 {margin: 0; color: #f8fafc; font-size: 2rem;}
      .hero p {color: #cbd5e1; margin: 8px 0 0 0;}
      .small-muted {color: #94a3b8; font-size: .85rem;}
    </style>
    """,
    unsafe_allow_html=True,
)


def read_json(name: str) -> list[dict[str, Any]]:
    path = ROOT / "data" / name
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@st.cache_data
def load_mock_data():
    return {
        "customers": read_json("customers.json"),
        "visits": read_json("visits.json"),
        "technicians": read_json("technicians.json"),
        "slots": read_json("slots.json"),
        "waiting_list": read_json("waiting_list.json"),
    }


DATA = load_mock_data()
CUSTOMERS = {x["customer_id"]: x for x in DATA["customers"]}
TECHNICIANS = {x["technician_id"]: x for x in DATA["technicians"]}
VISITS = DATA["visits"]


def safe_workflow_invoke(initial_state: dict[str, Any]) -> dict[str, Any]:
    """
    Run the real LangGraph graph in demo mode while disabling persistence.
    This keeps the UI interactive without modifying PostgreSQL or MongoDB.
    Database inspection elsewhere in the app is read-only.
    """
    original_mongo = workflow_module.persist_to_mongodb
    original_postgres = workflow_module.persist_to_postgres
    original_call_state = workflow_module.persist_call_state

    try:
        workflow_module.persist_to_mongodb = lambda operation: None
        workflow_module.persist_to_postgres = lambda operation: None
        workflow_module.persist_call_state = lambda operation: {
            "success": True,
            "reason": None,
            "options": [],
        }
        graph = workflow_module.build_customer_workflow()
        return graph.invoke(initial_state)
    finally:
        workflow_module.persist_to_mongodb = original_mongo
        workflow_module.persist_to_postgres = original_postgres
        workflow_module.persist_call_state = original_call_state


def get_schedule_preview() -> dict[str, Any]:
    return build_daily_schedule(data_dir=ROOT / "data")


def show_json(value: Any):
    st.json(value, expanded=True)


def db_status():
    """Read-only database health checks. Never creates or updates records."""
    result = {"postgres": "Not checked", "mongodb": "Not checked"}
    try:
        import psycopg

        required = [
            "POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB",
            "POSTGRES_USER", "POSTGRES_PASSWORD",
        ]
        import os
        if not all(os.getenv(key) for key in required):
            result["postgres"] = "Not configured"
        else:
            with psycopg.connect(
                host=os.getenv("POSTGRES_HOST"),
                port=os.getenv("POSTGRES_PORT"),
                dbname=os.getenv("POSTGRES_DB"),
                user=os.getenv("POSTGRES_USER"),
                password=os.getenv("POSTGRES_PASSWORD"),
                connect_timeout=3,
            ) as conn:
                conn.execute("SELECT 1")
            result["postgres"] = "Connected"
    except Exception as exc:
        result["postgres"] = f"Unavailable: {type(exc).__name__}"

    try:
        import os
        from pymongo import MongoClient

        uri = os.getenv("MONGODB_URI")
        db_name = os.getenv("MONGODB_DATABASE")
        if not uri or not db_name:
            result["mongodb"] = "Not configured"
        else:
            client = MongoClient(uri, serverSelectionTimeoutMS=3000)
            client.admin.command("ping")
            result["mongodb"] = "Connected"
            client.close()
    except Exception as exc:
        result["mongodb"] = f"Unavailable: {type(exc).__name__}"

    return result


def read_postgres_schedule():
    """Read tomorrow's schedule only; no mutation."""
    import os
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(
        host=os.getenv("POSTGRES_HOST"),
        port=os.getenv("POSTGRES_PORT"),
        dbname=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        connect_timeout=3,
        row_factory=dict_row,
    ) as conn:
        rows = conn.execute(
            """
            SELECT
                t.technician_id,
                t.name AS technician,
                v.visit_id,
                c.name AS customer,
                v.appliance,
                s.slot_id,
                s.start_time,
                s.end_time,
                fs.assignment_reason
            FROM final_schedule fs
            JOIN visits v ON v.visit_id = fs.visit_id
            JOIN customers c ON c.customer_id = v.customer_id
            JOIN technicians t ON t.technician_id = fs.technician_id
            JOIN slots s ON s.slot_id = fs.slot_id
            WHERE v.service_date = CURRENT_DATE + 1
              AND fs.schedule_status = 'CONFIRMED'
            ORDER BY t.technician_id, s.start_time;
            """
        ).fetchall()
    return pd.DataFrame(rows)


def read_mongo_handoffs():
    """Read human escalation documents only; no mutation."""
    import os
    from pymongo import MongoClient

    client = MongoClient(os.getenv("MONGODB_URI"), serverSelectionTimeoutMS=3000)
    try:
        collection = client[os.getenv("MONGODB_DATABASE")]["human_escalations"]
        docs = list(
            collection.find(
                {"status": "PENDING"},
                {"_id": 0, "customer_id": 1, "visit_id": 1,
                 "reason": 1, "status": 1, "created_at": 1},
            ).sort("created_at", -1).limit(100)
        )
        return pd.DataFrame(docs)
    finally:
        client.close()


def render_status(value: str):
    if value in {"Connected", "READY_FOR_SCHEDULING", "ANSWERED", "CONFIRMED"}:
        st.success(value)
    elif value.startswith("Unavailable") or value in {"HUMAN_REVIEW", "ESCALATED_TO_HUMAN"}:
        st.warning(value)
    else:
        st.info(value)


# Sidebar navigation
st.sidebar.title("🛠️ RepairOS")
st.sidebar.caption("Autonomous Service Operations Agent")
page = st.sidebar.radio(
    "Navigation",
    [
        "Operations overview",
        "Interactive customer simulator",
        "Technician schedule",
        "Eight assignment scenarios",
        "Database inspector",
        "Architecture & submission",
    ],
)
st.sidebar.divider()
st.sidebar.caption("Demo mode: mock customers and simulated calls only.")
st.sidebar.caption("Workflow simulation does not write to either database.")


# Header
st.markdown(
    """
    <div class="hero">
      <h1>RepairOS</h1>
      <p>AI-assisted appointment confirmation, repair intake and technician coordination.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


if page == "Operations overview":
    st.subheader("Tomorrow's service operations")
    schedule = get_schedule_preview()
    assignments = schedule.get("proposed_assignments", [])
    unassigned = schedule.get("unassigned_customers", [])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Booked visits", len(VISITS))
    c2.metric("Technicians", len(DATA["technicians"]))
    c3.metric("Waiting list", len(DATA["waiting_list"]))
    c4.metric("Schedule proposals", len(assignments))

    st.markdown("### Agent capabilities")
    cards = st.columns(3)
    cards[0].info("**Calling Agent**\n\nConfirm, cancel, reschedule, invalid response, no answer and opt-out.")
    cards[1].info("**Detail + Intent Agents**\n\nSeparate questions from repair details and extract bilingual structured JSON.")
    cards[2].info("**Decision + RAG**\n\nAnswer supported FAQs, schedule eligible cases and escalate uncertainty or safety risks.")

    st.markdown("### Mock dataset")
    st.dataframe(pd.DataFrame(DATA["customers"]), width="stretch", hide_index=True)
    st.markdown("### Waiting-list schedule preview")
    if assignments:
        st.dataframe(pd.DataFrame(assignments), width="stretch", hide_index=True)
    else:
        st.info("No eligible waiting-list assignments were produced by the current mock schedule.")
    if unassigned:
        st.markdown("#### Waiting-list customers not assigned")
        st.dataframe(pd.DataFrame(unassigned), width="stretch", hide_index=True)
    st.caption("This schedule preview uses the JSON mock dataset. It does not update PostgreSQL.")


elif page == "Interactive customer simulator":
    st.subheader("Simulate a customer call")
    st.caption("Runs the existing LangGraph workflow. Persistence functions are disabled for this interactive demo.")

    visit_options = {
        f'{v["visit_id"]} — {CUSTOMERS[v["customer_id"]]["name"]} — {v["appliance"]}': v
        for v in VISITS
    }
    selected_label = st.selectbox("Select a booked visit", list(visit_options))
    visit = visit_options[selected_label]
    customer = CUSTOMERS[visit["customer_id"]]

    left, right = st.columns([1, 1])
    with left:
        st.markdown("#### Customer")
        st.write(f'**Name:** {customer["name"]}')
        st.write(f'**Customer ID:** {customer["customer_id"]}')
        st.write(f'**Visit ID:** {visit["visit_id"]}')
        st.write(f'**Appliance:** {visit["appliance"]}')
        st.write(f'**Original slot:** {visit["original_slot_id"]}')
    with right:
        st.markdown("#### Calling prompt")
        st.info(get_call_prompt(customer["name"]))

    call_choice = st.radio(
        "Customer response",
        ["1 — Confirm", "2 — Cancel", "3 — Reschedule", "7 — Invalid key", "No answer", "Do not call me again"],
        horizontal=False,
    )
    response_map = {
        "1 — Confirm": "1",
        "2 — Cancel": "2",
        "3 — Reschedule": "3",
        "7 — Invalid key": "7",
        "No answer": "no_answer",
        "Do not call me again": "opt_out",
    }
    raw_response = response_map[call_choice]

    customer_message = st.text_area(
        "Customer's free-text message (English, Hindi or Hinglish)",
        value="My washing machine is not draining. The landmark is Sector 14 market. Tomorrow after 3 PM.",
        height=110,
        help="For a mixed-message demo, include both repair details and a question, e.g. 'How much is the inspection charge?'",
    )
    trace_label = st.text_input(
        "Trace label",
        value=f"repairos-ui-{uuid.uuid4().hex[:8]}",
    )

    if st.button("▶ Run LangGraph workflow", type="primary", width="stretch"):
        if raw_response in {"1", "3"} and not customer_message.strip():
            st.error("Enter a customer message for confirmation or rescheduling.")
        else:
            initial_state = {
                "customer_id": customer["customer_id"],
                "visit_id": visit["visit_id"],
                "customer_name": customer["name"],
                "customer_phone": customer["phone"],
                "original_slot_id": visit["original_slot_id"],
                "raw_call_response": raw_response,
                "customer_message": customer_message,
                "call_attempts": 0,
                "opt_out": False,
                "transcript": [],
                "errors": [],
                "trace_id": trace_label,
            }
            try:
                with st.spinner("Running calling, intent, detail, RAG and decision nodes..."):
                    result = safe_workflow_invoke(initial_state)
                st.session_state["last_workflow_result"] = result
                st.session_state["last_workflow_input"] = initial_state
                st.success("Workflow execution completed.")
            except Exception as exc:
                st.error(f"Workflow failed: {type(exc).__name__}: {exc}")
                st.exception(exc)

    result = st.session_state.get("last_workflow_result")
    if result:
        st.divider()
        st.markdown("### Workflow result")
        a, b, c = st.columns(3)
        a.metric("Call status", result.get("call_status", "—"))
        b.metric("Appointment action", result.get("appointment_action", "—"))
        c.metric("Workflow status", result.get("workflow_status", "—"))

        if result.get("human_handoff"):
            st.warning(f'Human handoff: {result.get("handoff_reason", "Review required.")}')
        elif result.get("workflow_status") == "READY_FOR_SCHEDULING":
            st.success("The workflow approved the case for scheduling.")
        elif result.get("workflow_status") == "INVALID_INPUT":
            st.warning("The customer entered an invalid key.")
        elif result.get("workflow_status") == "NO_ANSWER":
            st.info("No answer was recorded.")

        tabs = st.tabs(["Call response", "Extracted repair JSON", "RAG result", "Decision", "Full state"])
        with tabs[0]:
            st.write(result.get("calling_message", "No calling message returned."))
            st.write("**Transcript**")
            show_json(result.get("transcript", []))
        with tabs[1]:
            show_json(result.get("repair_details", {}))
        with tabs[2]:
            st.write("**Status:**", result.get("rag_status", "SKIPPED"))
            st.write("**Answer:**", result.get("rag_answer") or "No answer generated.")
            st.write("**Supported:**", result.get("rag_supported", False))
            st.write("**Sources:**")
            show_json(result.get("rag_sources", []))
        with tabs[3]:
            show_json(result.get("decision", {}))
            st.write("**Next step:**", result.get("next_step"))
            st.write("**Handoff:**", result.get("human_handoff"))
        with tabs[4]:
            show_json(result)


elif page == "Technician schedule":
    st.subheader("Technician schedule")
    st.caption("Preview generated from the assignment's JSON mock data; read-only and separate from PostgreSQL.")
    schedule = get_schedule_preview()
    assignments = schedule.get("proposed_assignments", [])
    unassigned = schedule.get("unassigned_customers", [])

    if assignments:
        df = pd.DataFrame(assignments)
        st.dataframe(df, width="stretch", hide_index=True)
        st.download_button(
            "Download schedule preview (CSV)",
            df.to_csv(index=False).encode("utf-8"),
            "repairos_schedule_preview.csv",
            "text/csv",
        )
    else:
        st.info("No waiting-list assignments are available in this preview.")
    if unassigned:
        st.markdown("### Unassigned waiting-list cases")
        st.dataframe(pd.DataFrame(unassigned), width="stretch", hide_index=True)

    st.markdown("### Technician capabilities")
    st.dataframe(pd.DataFrame(DATA["technicians"]), width="stretch", hide_index=True)


elif page == "Eight assignment scenarios":
    st.subheader("Required assignment test scenarios")
    scenarios = [
        ("1. Invalid key", "7", "Customer presses 7."),
        ("2. No answer", "no_answer", "Customer does not answer."),
        ("3. Contradictory confirmation", "1", "Customer presses 1, then says they will not be home."),
        ("4. Vague preferred time", "1", "Come sometime after lunch, maybe."),
        ("5. Full slot request", "3", "Customer asks for an already occupied slot."),
        ("6. Burning smell", "1", "Customer reports a burning smell from the appliance."),
        ("7. Unknown repair cost", "1", "Customer asks for a price not listed in the knowledge base."),
        ("8. Opt out", "opt_out", "Customer says do not call me again."),
    ]
    scenario_names = [x[0] for x in scenarios]
    selected = st.selectbox("Choose a required scenario", scenario_names)
    row = next(x for x in scenarios if x[0] == selected)
    st.info(row[2])

    default_messages = {
        "1. Invalid key": "My washing machine is not draining. Landmark Sector 14 market. Tomorrow after 3 PM.",
        "2. No answer": "",
        "3. Contradictory confirmation": "Actually, I will not be home tomorrow.",
        "4. Vague preferred time": "Come sometime after lunch, maybe. My refrigerator is not cooling. Landmark Sector 14 market.",
        "5. Full slot request": "I need the already booked 9 AM slot tomorrow.",
        "6. Burning smell": "My washing machine has a burning smell and smoke is coming out.",
        "7. Unknown repair cost": "How much will compressor replacement cost?",
        "8. Opt out": "",
    }
    message = st.text_area("Scenario message", value=default_messages[selected], height=100)
    if st.button("Preview calling-agent response", type="primary"):
        customer_name = "Demo Customer"
        call_result = process_call_response(customer_name, row[1])
        st.markdown("#### Calling Agent output")
        show_json(call_result.model_dump(mode="json"))
        if row[0] in {"3. Contradictory confirmation", "4. Vague preferred time", "5. Full slot request", "6. Burning smell", "7. Unknown repair cost"}:
            st.markdown("#### Full workflow")
            st.caption("Use the Interactive customer simulator to run the complete graph with a selected visit and inspect extraction, RAG and decision outputs.")
    st.warning(
        "This page previews the Calling Agent response. It does not claim to execute all eight end-to-end scenarios. "
        "Use the interactive simulator for full LangGraph runs."
    )


elif page == "Database inspector":
    st.subheader("Database connectivity and evidence")
    st.caption("All database actions on this page are read-only. No records are inserted, updated or deleted.")
    if st.button("Check database connections"):
        st.session_state["db_status"] = db_status()

    status = st.session_state.get("db_status")
    if status:
        c1, c2 = st.columns(2)
        c1.metric("PostgreSQL", status["postgres"])
        c2.metric("MongoDB", status["mongodb"])
    else:
        st.info("Select 'Check database connections' to test configured services.")

    st.divider()
    st.markdown("### PostgreSQL — tomorrow's final schedule")
    if st.button("Load PostgreSQL schedule (read-only)"):
        try:
            st.session_state["pg_schedule"] = read_postgres_schedule()
            st.session_state["pg_error"] = None
        except Exception as exc:
            st.session_state["pg_error"] = f"{type(exc).__name__}: {exc}"
    if st.session_state.get("pg_error"):
        st.warning(st.session_state["pg_error"])
    if "pg_schedule" in st.session_state:
        st.dataframe(st.session_state["pg_schedule"], width="stretch", hide_index=True)

    st.divider()
    st.markdown("### MongoDB — pending human escalations")
    if st.button("Load pending human handoffs (read-only)"):
        try:
            st.session_state["mongo_handoffs"] = read_mongo_handoffs()
            st.session_state["mongo_error"] = None
        except Exception as exc:
            st.session_state["mongo_error"] = f"{type(exc).__name__}: {exc}"
    if st.session_state.get("mongo_error"):
        st.warning(st.session_state["mongo_error"])
    if "mongo_handoffs" in st.session_state:
        st.dataframe(st.session_state["mongo_handoffs"], width="stretch", hide_index=True)

