
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS
from langchain_google_genai import GoogleGenerativeAIEmbeddings


load_dotenv()

# Project-level data directory.
PROJECT_ROOT = Path(__file__).resolve().parents[3]

KNOWLEDGE_DIR = PROJECT_ROOT / "data" / "knowledge_base"

INDEX_DIR = KNOWLEDGE_DIR / "faiss_index"

DOCUMENT_FILES = [
    KNOWLEDGE_DIR / "faq.txt",
    KNOWLEDGE_DIR / "pricing.txt",
]

EMBEDDING_MODEL = "models/gemini-embedding-001"

# Initial retrieval threshold. We will calibrate this
# against actual retrieval results.
RELEVANCE_THRESHOLD = 0.60


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    """Initialize Google's embedding model."""

    return GoogleGenerativeAIEmbeddings(
        model=EMBEDDING_MODEL
    )


def load_documents() -> list[Document]:
    """Load FAQ and pricing documents as separate records."""

    documents = []

    for file_path in DOCUMENT_FILES:

        if not file_path.exists():
            raise FileNotFoundError(
                f"Knowledge-base document not found: {file_path}"
            )

        content = file_path.read_text(encoding="utf-8")

        # Each paragraph becomes an independent document.
        paragraphs = [
            paragraph.strip()
            for paragraph in content.split("\n\n")
            if paragraph.strip()
        ]

        for paragraph in paragraphs:
            documents.append(
                Document(
                    page_content=paragraph,
                    metadata={
                        "source": file_path.name,
                        "category": file_path.stem,
                    },
                )
            )

    if not documents:
        raise ValueError("Knowledge base contains no documents.")

    return documents


def build_vector_store() -> FAISS:
    """Create embeddings and build the FAISS index."""

    documents = load_documents()

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=600,
        chunk_overlap=80,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    chunks = splitter.split_documents(documents)

    embeddings = get_embeddings()

    vector_store = FAISS.from_documents(
        documents=chunks,
        embedding=embeddings,
    )

    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    vector_store.save_local(str(INDEX_DIR))

    print("FAISS index created successfully.")
    print(f"Documents loaded: {len(documents)}")
    print(f"Chunks indexed: {len(chunks)}")
    print(f"Index location: {INDEX_DIR}")

    return vector_store


def load_vector_store() -> FAISS:
    """Load an existing FAISS index from disk."""

    if not INDEX_DIR.exists():
        raise FileNotFoundError(
            "FAISS index does not exist. "
            "Run python -m repairos.rag.build_index first."
        )

    embeddings = get_embeddings()

    return FAISS.load_local(
        str(INDEX_DIR),
        embeddings,
        allow_dangerous_deserialization=True,
    )


import re


APPLIANCE_ALIASES = {
    "washing machine": ["washing machine", "washer"],
    "refrigerator": ["refrigerator", "fridge"],
    "microwave": ["microwave"],
    "air conditioner": ["air conditioner", "ac", "a/c"],
    "dishwasher": ["dishwasher"],
}

PRICE_TERMS = {
    "price",
    "pricing",
    "cost",
    "charge",
    "charges",
    "how much",
    "rate",
    "fee",
    "fees",
}

SERVICE_TERMS = {
    "inspection",
    "diagnosis",
    "repair",
    "replacement",
    "labour",
    "labor",
    "drainage",
    "cooling",
    "heating",
    "motor",
    "thermostat",
    "compressor",
}


def normalize_text(text: str) -> str:
    """Normalize text for simple evidence matching."""
    return re.sub(r"[^a-z0-9\s]", " ", text.lower()).strip()


def is_price_question(question: str) -> bool:
    """Identify questions asking about service charges."""
    normalized = normalize_text(question)

    return any(
        term in normalized
        for term in PRICE_TERMS
    )


def filter_pricing_evidence(
    question: str,
    documents: list[dict],
) -> list[dict]:
    """
    Require pricing evidence to match the requested
    appliance and any explicitly requested service/component.
    """

    normalized_question = normalize_text(question)

    # Identify the appliance mentioned by the customer.
    requested_appliance = None

    for appliance, aliases in APPLIANCE_ALIASES.items():
        if any(
            re.search(
                r"\b" + re.escape(alias) + r"\b",
                normalized_question,
            )
            for alias in aliases
        ):
            requested_appliance = appliance
            break

    # Without an identifiable appliance, do not quote a price.
    if requested_appliance is None:
        return []

    # Identify the requested repair/service component.
    requested_services = [
        term
        for term in SERVICE_TERMS
        if re.search(
            r"\b" + re.escape(term) + r"\b",
            normalized_question,
        )
    ]

    validated = []

    for document in documents:
        if document["category"] != "pricing":
            continue

        content = normalize_text(document["content"])

        # Appliance must appear in the evidence.
        appliance_aliases = APPLIANCE_ALIASES[
            requested_appliance
        ]

        appliance_matches = any(
            re.search(
                r"\b" + re.escape(alias) + r"\b",
                content,
            )
            for alias in appliance_aliases
        )

        if not appliance_matches:
            continue

        # If a service/component was explicitly requested,
        # it must also appear in the evidence.
        if requested_services and not any(
            re.search(
                r"\b" + re.escape(service) + r"\b",
                content,
            )
            for service in requested_services
        ):
            continue

        validated.append(document)

    return validated


def retrieve_documents(
    question: str,
    k: int = 5,
    threshold: float = RELEVANCE_THRESHOLD,
) -> dict:
    """
    Retrieve relevant documents and validate pricing evidence.
    """

    if not question or not question.strip():
        return {
            "found": False,
            "documents": [],
            "reason": "Empty question.",
        }

    vector_store = load_vector_store()

    results = vector_store.similarity_search_with_relevance_scores(
        question,
        k=k,
    )

    relevant_documents = []

    for document, score in results:

        if score >= threshold:
            relevant_documents.append(
                {
                    "content": document.page_content,
                    "source": document.metadata.get("source"),
                    "category": document.metadata.get("category"),
                    "relevance_score": round(float(score), 4),
                }
            )

    # Apply stricter validation to price questions.
    if is_price_question(question):
        relevant_documents = filter_pricing_evidence(
            question,
            relevant_documents,
        )

    if not relevant_documents:
        return {
            "found": False,
            "documents": [],
            "reason": (
                "No sufficiently relevant and validated "
                "information was found in the knowledge base."
            ),
        }

    return {
        "found": True,
        "documents": relevant_documents,
        "reason": None,
    }
