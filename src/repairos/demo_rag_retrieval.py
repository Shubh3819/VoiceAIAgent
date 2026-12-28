
from repairos.rag.knowledge_base import retrieve_documents


def main():

    questions = [
        "What is the inspection charge for a washing machine?",
        "Can I reschedule my appointment?",
        "What should I do if my refrigerator produces smoke?",
        "How much does compressor replacement cost?",
    ]

    for question in questions:

        print("\n" + "=" * 65)
        print("QUESTION:", question)
        print("=" * 65)

        result = retrieve_documents(question)

        if not result["found"]:
            print("NO RELIABLE INFORMATION FOUND")
            print("Reason:", result["reason"])
            print("Next action: HUMAN REVIEW")
            continue

        for document in result["documents"]:
            print("\nSource:", document["source"])
            print("Category:", document["category"])
            print("Relevance:", document["relevance_score"])
            print("Content:", document["content"])


if __name__ == "__main__":
    main()
