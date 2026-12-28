import os

from dotenv import load_dotenv
from langchain_groq import ChatGroq
from pydantic import BaseModel, Field

from repairos.agents.detail_collection import detect_safety_risk

load_dotenv()


class IntentClassification(BaseModel):
    """Separates repair information from customer support questions."""

    repair_message: str = Field(
        description=(
            "The complete repair-related message, including appliance "
            "problem, address landmark and preferred appointment time. "
            "Do not discard any repair details."
        )
    )

    customer_question: str = Field(
        default="",
        description=(
            "A separate question about service policies, prices, "
            "rescheduling, or other customer support topics. "
            "Empty string if no separate question exists."
        ),
    )

    preferred_time: str | None = Field(
        default=None,
        description=(
            "The appointment time preference explicitly mentioned "
            "by the customer. Preserve vague expressions as stated. "
            "Do not invent an exact time."
        ),
    )


SYSTEM_PROMPT = """
You are the Intent Detection Agent for RepairOS.

Your job is to separate a customer's message into:
1. Repair information.
2. A separate customer support question, if present.
3. The customer's preferred appointment time, if mentioned.

Rules:
- Understand English, Hindi and Hinglish.
- Preserve the original meaning.
- Do not invent information.
- Keep appliance problems, landmarks and appointment preferences
  in repair_message.
- Put questions about prices, service policies or procedures
  in customer_question.
- Do not classify a repair problem as a customer question.
- If there is no separate customer question, return an empty string.
- Preserve vague time preferences exactly. For example,
  "after lunch, maybe" must not become an exact time.
- Do not omit information from the customer's message.
- Return only the requested structured fields.
"""


def get_intent_classifier():
    """Create the configured Groq model with Pydantic structured output."""
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is missing.")

    model = ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        temperature=0,
        api_key=api_key,
    )

    return model.with_structured_output(
        IntentClassification,
        method="json_schema",
        strict=False,
    )


def classify_customer_intent(message: str) -> IntentClassification:
    """Separate repair information from customer questions."""
    if not message.strip():
        raise ValueError("Customer message cannot be empty.")

    # Never delay safety handling with another LLM call.
    if detect_safety_risk(message):
        return IntentClassification(
            repair_message=message,
            customer_question="",
            preferred_time=None,
        )

    classifier = get_intent_classifier()
    result = classifier.invoke([
        ("system", SYSTEM_PROMPT),
        ("human", message),
    ])

    if not result.repair_message.strip():
        raise ValueError(
            "Intent classifier returned an empty repair message."
        )

    return result
