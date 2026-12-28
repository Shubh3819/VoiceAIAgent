
from repairos.rag.answer_generator import answer_customer_question


def main():

    questions = [
        "What is the inspection charge for a washing machine?",
        "Can I reschedule my appointment?",
        "What should I do if my refrigerator produces smoke?",
        "How much does compressor replacement cost?",
    ]

    for question in questions:

        print("\n" + "=" * 65)
        print("CUSTOMER:", question)
        print("=" * 65)

        result = answer_customer_question(question)

        if result["requires_human"]:
            print("STATUS: HUMAN REVIEW")
            print("Reason:", result["reason"])
            continue

        print("STATUS: ANSWERED")
        print("Answer:", result["answer"])

        print("\nEvidence used:")

        for source in result["sources"]:
            print("-", source["source"])
            print(" ", source["content"])


if __name__ == "__main__":
    main()
