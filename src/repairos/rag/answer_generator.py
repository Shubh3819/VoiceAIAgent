
from __future__ import annotations

import os
from typing import Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from langchain_google_genai import ChatGoogleGenerativeAI

from repairos.rag.knowledge_base import retrieve_documents


load_dotenv()


# ==================================================
# STRUCTURED RESPONSE
# ==================================================

class CustomerAnswer(BaseModel):
    answer: str = Field(
        description="A concise answer for the customer."
    )

    supported: bool = Field(
        description="Whether the supplied evidence supports the answer."
    )

    cited_document_indices: list[int] = Field(
        description=(
            "Zero-based indices of retrieved evidence documents "
            "used to formulate the answer."
        )
    )

    requires_human: bool = Field(
        description="Whether a human operator must handle the question."
    )

    reason: Optional[str] = Field(
        default=None,
        description="Reason for abstaining or escalating."
    )


# ==================================================
# GEMINI CONFIGURATION
# ==================================================

SYSTEM_PROMPT = """
You are the customer support knowledge assistant for RepairOS.

Answer customer questions using ONLY the supplied knowledge-base
evidence.

STRICT RULES:

1. Never use outside knowledge to answer service-policy or pricing
   questions.
2. Never invent prices, discounts, policies, guarantees or services.
3. Do not infer a price from a similar appliance or repair.
4. If the evidence does not directly support the answer, abstain.
5. If the requested information is missing, set supported=false
   and requires_human=true.
6. Cite the zero-based document indices that support your answer.
7. Never cite a document that does not support the answer.
8. Keep answers concise and understandable.
9. Do not provide appliance repair instructions or technical
   diagnoses.
10. If evidence contains fictional assignment prices, describe
    them as listed service charges, not actual market prices.

If you cannot answer confidently from the supplied evidence:
- Set supported=false.
- Set requires_human=true.
- Explain why in reason.
- Do not guess.
"""


def get_answer_model():
    """Create Gemini with a structured response schema."""

    api_key = os.getenv("GOOGLE_API_KEY")

    if not api_key:
        raise RuntimeError(
            "GOOGLE_API_KEY is missing from the .env file."
        )

    model = ChatGoogleGenerativeAI(
        model=os.getenv("GOOGLE_MODEL", "gemini-3.8-flash"),
        google_api_key=api_key,
    )

    return model.with_structured_output(CustomerAnswer)


# ==================================================
# ANSWER GENERATION
# ==================================================

def answer_customer_question(question: str) -> dict:
    """
    Retrieve evidence and generate a grounded customer answer.

    If evidence is missing or Gemini cannot support an answer,
    the request is escalated to a human.
    """

    if not question or not question.strip():
        return {
            "answer": None,
            "supported": False,
            "requires_human": True,
            "reason": "Customer question is empty.",
            "sources": [],
        }

    # Step 1: Retrieve evidence.
    retrieval = retrieve_documents(question)

    if not retrieval["found"]:
        return {
            "answer": None,
            "supported": False,
            "requires_human": True,
            "reason": retrieval["reason"],
            "sources": [],
        }

    documents = retrieval["documents"]

    # Step 2: Prepare evidence for Gemini.
    evidence = "\n\n".join(
        [
            (
                f"DOCUMENT INDEX: {index}\n"
                f"SOURCE: {document['source']}\n"
                f"CATEGORY: {document['category']}\n"
                f"CONTENT: {document['content']}"
            )
            for index, document in enumerate(documents)
        ]
    )

    # Step 3: Generate structured answer.
    model = get_answer_model()

        # Step 3: Generate structured answer safely.
    try:
        model = get_answer_model()

        result = model.invoke([
            ("system", SYSTEM_PROMPT),
            (
                "human",
                f"""
CUSTOMER QUESTION:
{question}

RETRIEVED KNOWLEDGE-BASE EVIDENCE:
{evidence}

Answer the customer using only this evidence.
"""
            ),
        ])

    except Exception as error:
        return {
            "answer": None,
            "supported": False,
            "requires_human": True,
            "reason": (
                "The knowledge assistant could not generate "
                "a reliable response. Human review is required. "
                f"Technical detail: {type(error).__name__}"
            ),
            "sources": [],
        }

    # Step 4: Validate cited document indices.
    valid_indices = set(range(len(documents)))

    citations_valid = (
        bool(result.cited_document_indices)
        and all(
            index in valid_indices
            for index in result.cited_document_indices
        )
    )

    # Step 5: Fail safely if the model abstains or
    # produces invalid evidence references.
    if (
        not result.supported
        or result.requires_human
        or not citations_valid
    ):
        return {
            "answer": None,
            "supported": False,
            "requires_human": True,
            "reason": (
                result.reason
                or "The answer could not be validated against evidence."
            ),
            "sources": [],
        }

    cited_sources = [
        {
            "source": documents[index]["source"],
            "category": documents[index]["category"],
            "content": documents[index]["content"],
        }
        for index in result.cited_document_indices
    ]

    return {
        "answer": result.answer,
        "supported": True,
        "requires_human": False,
        "reason": None,
        "sources": cited_sources,
    }
