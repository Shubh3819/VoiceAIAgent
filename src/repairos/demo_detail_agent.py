
import json

from repairos.agents.detail_collection import extract_repair_details


def main():
    message = (
        "Meri washing machine mein paani drain nahi ho raha. "
        "Ghar Sector 14 market ke paas hai. "
        "Kal 3 baje ke baad aa jaana."
    )

    print("\nCUSTOMER MESSAGE:")
    print(message)

    result = extract_repair_details(message)

    print("\nEXTRACTED JSON:")
    print(
        json.dumps(
            result.model_dump(mode="json"),
            indent=4,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
