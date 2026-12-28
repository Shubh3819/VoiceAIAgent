
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any

from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.database import Database


load_dotenv()


class MongoStore:
    """Persistence layer for RepairOS agent activity."""

    def __init__(self) -> None:
        uri = os.getenv("MONGODB_URI")
        database_name = os.getenv("MONGODB_DATABASE")

        if not uri or not database_name:
            raise ValueError(
                "MONGODB_URI and MONGODB_DATABASE must be configured."
            )

        self.client = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
        )

        # Verify the connection immediately.
        self.client.admin.command("ping")

        self.db: Database = self.client[database_name]

        self.transcripts = self.db["transcripts"]
        self.extraction_results = self.db["extraction_results"]
        self.decision_logs = self.db["decision_logs"]
        self.human_escalations = self.db["human_escalations"]

    @staticmethod
    def _timestamp() -> datetime:
        return datetime.now(timezone.utc)

    def save_transcript(
        self,
        customer_id: str,
        visit_id: str,
        messages: list[dict[str, Any]],
        trace_id: str | None = None,
    ) -> str:
        document = {
            "customer_id": customer_id,
            "visit_id": visit_id,
            "messages": messages,
            "trace_id": trace_id,
            "created_at": self._timestamp(),
        }

        result = self.transcripts.insert_one(document)
        return str(result.inserted_id)

    def save_extraction(
        self,
        customer_id: str,
        visit_id: str,
        extracted_details: dict[str, Any],
        trace_id: str | None = None,
    ) -> str:
        document = {
            "customer_id": customer_id,
            "visit_id": visit_id,
            "extracted_details": extracted_details,
            "trace_id": trace_id,
            "created_at": self._timestamp(),
        }

        result = self.extraction_results.insert_one(document)
        return str(result.inserted_id)

    def save_decision(
        self,
        customer_id: str,
        visit_id: str,
        decision: dict[str, Any],
        trace_id: str | None = None,
    ) -> str:
        document = {
            "customer_id": customer_id,
            "visit_id": visit_id,
            "decision": decision,
            "trace_id": trace_id,
            "human_handoff": decision.get("requires_human", False),
            "created_at": self._timestamp(),
        }

        result = self.decision_logs.insert_one(document)
        return str(result.inserted_id)

    def save_human_escalation(
        self,
        customer_id: str,
        visit_id: str,
        reason: str,
        details: dict[str, Any] | None = None,
        trace_id: str | None = None,
    ) -> str:
        document = {
            "customer_id": customer_id,
            "visit_id": visit_id,
            "reason": reason,
            "details": details or {},
            "status": "PENDING",
            "trace_id": trace_id,
            "created_at": self._timestamp(),
        }

        result = self.human_escalations.insert_one(document)
        return str(result.inserted_id)

    def get_pending_escalations(self) -> list[dict[str, Any]]:
        return list(
            self.human_escalations.find(
                {"status": "PENDING"},
                {"_id": 0},
            )
        )

    def close(self) -> None:
        self.client.close()
