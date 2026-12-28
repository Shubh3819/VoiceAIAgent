
import os
import re

from dotenv import load_dotenv
from langchain_groq import ChatGroq

from repairos.schemas import RepairDetails, Urgency

load_dotenv()


SYSTEM_PROMPT = """
You are the Detail Collection Agent for a home appliance repair service.

Extract appliance, issue description, address landmark, preferred appointment
slot, language and urgency from English, Hindi or Hinglish messages.

Rules:
- Return appliance and issue description in English.
- Do not invent missing information.
- Preserve the customer's exact time preference; do not guess an exact time.
- Identify missing required fields and ask for them.
- A vague time such as "after lunch, maybe" is NOT a confirmed time slot.
  Preserve it and request a specific available time.
- Burning smell, smoke, sparks or fire require immediate human review ONLY
  when the customer reports that the hazard is actually present.
- Explicit negations such as "no burning smell", "there is no smoke",
  "no sparks", "not urgent", and their Hindi/Hinglish equivalents must NOT
  be classified as emergencies merely because they contain safety keywords.
- Distinguish between a reported hazard and a denied or hypothetical hazard.
- If the customer explicitly says the repair is routine and non-urgent,
  and reports no safety hazards, classify urgency as normal.
- If urgency genuinely cannot be established, use unknown.
- Do not diagnose electrical or appliance faults.
- Confidence must be between 0 and 1.
- Language must be exactly one of: en, hi, hinglish, unknown.
- Urgency must be exactly one of: normal, urgent, emergency, unknown.

Required information:
- Appliance
- Issue description
- Address landmark
- Preferred time slot

Output requirements:
- Return a valid JSON object only.
- Use exactly these fields:
  appliance, issue_description, landmark, preferred_slot,
  language, urgency, missing_fields, requires_human,
  needs_clarification, clarification_question, confidence.
- Use null for unavailable string fields.
- Use an empty array when missing_fields has no entries.
- Do not omit any fields.
"""


REQUIRED_FIELDS = [
    "appliance",
    "issue_description",
    "landmark",
    "preferred_slot",
]


SAFETY_PATTERNS = [
    r"\bburning smell\b",
    r"\bsmell of burning\b",
    r"\bsmoke\b",
    r"\bsparks?\b",
    r"\bfire\b",
    r"\bjalne ki smell\b",
    r"\bjalne ki boo\b",
    r"\bdhuaan\b",
    r"\baag lag\b",
]


# Negation is evaluated within each clause.
NEGATION_PATTERNS = [
    r"\bno\b",
    r"\bnot\b",
    r"\bwithout\b",
    r"\bnever\b",
    r"\bneither\b",
    r"\bdoesn't\b",
    r"\bdoes not\b",
    r"\bisn't\b",
    r"\bis not\b",
    r"\baren't\b",
    r"\bare not\b",
    r"\bno sign of\b",
    r"\bnot experiencing\b",
    r"\bnahi\b",
    r"\bnahin\b",
    r"\bnahi hai\b",
    r"\bnahin hai\b",
    r"\bmat\b",
    r"\bbilkul nahi\b",
]


CLAUSE_SPLIT_PATTERN = (
    r"[.!?;]|\bbut\b|\bhowever\b|\balthough\b|\bwhereas\b|"
    r"\blekin\b|\bmagar\b"
)


VAGUE_TIME_PATTERNS = [
    r"\bafter lunch\b",
    r"\bsometime after lunch\b",
    r"\bafter lunch.*maybe\b",
    r"\bmaybe.*after lunch\b",
    r"\bin the afternoon\b",
    r"\bsometime in the afternoon\b",
    r"\banytime later\b",
    r"\bsometime later\b",
    r"\bwhenever.*convenient\b",
    r"\bnot sure.*time\b",
    r"\bmaybe around\b",
    r"\bdopahar ke baad\b",
    r"\bdupehar ke baad\b",
    r"\bkhane ke baad\b",
    r"\bkabhi bhi.*baad\b",
    r"\bshayad\b",
]


NON_URGENT_PATTERNS = [
    r"\broutine\b",
    r"\bnon[- ]urgent\b",
    r"\bnot urgent\b",
    r"\bno urgency\b",
    r"\bnot an emergency\b",
    r"\bno emergency\b",
    r"\bnormal repair\b",
    r"\bjaldi ki zaroorat nahi\b",
    r"\bemergency nahi hai\b",
    r"\bemergency nahin hai\b",
    r"\bkoi emergency nahi\b",
    r"\bkoi emergency nahin\b",
]


LANGUAGE_MAPPING = {
    "english": "en",
    "en": "en",
    "hindi": "hi",
    "hi": "hi",
    "hinglish": "hinglish",
    "unknown": "unknown",
}


URGENCY_MAPPING = {
    "normal": Urgency.NORMAL,
    "urgent": Urgency.URGENT,
    "emergency": Urgency.EMERGENCY,
    "unknown": Urgency.UNKNOWN,
}


def detect_safety_risk(message: str) -> bool:
    """
    Detect positively reported safety hazards.

    Negated symptoms do not trigger emergency escalation.
    A new clause after contrast words such as 'but' is evaluated separately.
    """
    clauses = re.split(
        CLAUSE_SPLIT_PATTERN,
        message.lower(),
    )

    for clause in clauses:
        has_hazard = any(
            re.search(pattern, clause)
            for pattern in SAFETY_PATTERNS
        )

        if not has_hazard:
            continue

        is_negated = any(
            re.search(pattern, clause)
            for pattern in NEGATION_PATTERNS
        )

        if not is_negated:
            return True

    return False


def explicitly_non_urgent(message: str) -> bool:
    """
    Detect clear customer statements that the repair is non-urgent.

    This is used only when the LLM returns UNKNOWN. It does not override
    positive safety hazards because those are checked before extraction.
    """
    text = message.lower()

    return any(
        re.search(pattern, text)
        for pattern in NON_URGENT_PATTERNS
    )


def has_vague_time_preference(message: str) -> bool:
    """Return True when the customer has not committed to a specific time."""
    text = message.lower()

    return any(
        re.search(pattern, text)
        for pattern in VAGUE_TIME_PATTERNS
    )


def get_llm_extractor():
    """Create the configured Groq model with JSON output."""
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is missing. Add it to your .env file."
        )

    model = ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        temperature=0,
        api_key=api_key,
    )

    return model.with_structured_output(
        RepairDetails,
        method="json_mode",
    )


def extract_repair_details(customer_message: str) -> RepairDetails:
    """Extract repair details and require clarification for vague time choices."""

    if not customer_message or not customer_message.strip():
        raise ValueError("Customer message cannot be empty.")

    # Positively reported hazards always take priority.
    if detect_safety_risk(customer_message):
        return RepairDetails(
            issue_description=customer_message,
            urgency=Urgency.EMERGENCY,
            requires_human=True,
            needs_clarification=False,
            confidence=1.0,
        )

    extractor = get_llm_extractor()

    result = extractor.invoke([
        ("system", SYSTEM_PROMPT),
        ("human", customer_message),
    ])

    raw_language = str(result.language).lower().strip()
    language = LANGUAGE_MAPPING.get(raw_language, "unknown")

    raw_urgency = str(result.urgency).lower().strip()
    urgency = URGENCY_MAPPING.get(
        raw_urgency,
        Urgency.UNKNOWN,
    )

    # Deterministic fallback:
    # If the model cannot establish urgency but the customer explicitly
    # describes the repair as routine/non-urgent, classify it as NORMAL.
    # Do not override URGENT or EMERGENCY classifications from the model.
    if (
        urgency == Urgency.UNKNOWN
        and explicitly_non_urgent(customer_message)
    ):
        urgency = Urgency.NORMAL

    result = result.model_copy(
        update={
            "language": language,
            "urgency": urgency,
        }
    )

    missing = [
        field
        for field in REQUIRED_FIELDS
        if not getattr(result, field)
    ]

    vague_time = has_vague_time_preference(customer_message)

    needs_clarification = (
        bool(missing)
        or bool(result.needs_clarification)
        or vague_time
    )

    clarification_question = result.clarification_question

    if vague_time:
        clarification_question = (
            "You mentioned a flexible time preference. "
            "Could you choose a specific available appointment slot?"
        )

    elif missing and not clarification_question:
        clarification_question = (
            "Could you please provide the missing information: "
            + ", ".join(missing)
            + "?"
        )

    return result.model_copy(
        update={
            "missing_fields": missing,
            "needs_clarification": needs_clarification,
            "clarification_question": clarification_question,
        }
    )
