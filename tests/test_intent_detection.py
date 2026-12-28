
from repairos.agents.intent_detection import (
    IntentClassification,
    classify_customer_intent,
)


def test_mixed_message_is_separated(monkeypatch):
    expected = IntentClassification(
        repair_message=(
            "My washing machine is not draining. "
            "Landmark is Sector 14 market. "
            "Tomorrow after 3 PM."
        ),
        customer_question="How much is the inspection charge?",
        preferred_time="Tomorrow after 3 PM",
    )

    class MockClassifier:
        def invoke(self, messages):
            return expected

    monkeypatch.setattr(
        "repairos.agents.intent_detection.get_intent_classifier",
        lambda: MockClassifier(),
    )

    result = classify_customer_intent(
        "My washing machine is not draining. "
        "How much is the inspection charge? "
        "Landmark is Sector 14 market. "
        "Tomorrow after 3 PM."
    )

    assert "washing machine" in result.repair_message.lower()
    assert "inspection charge" in result.customer_question.lower()
    assert result.preferred_time == "Tomorrow after 3 PM"


def test_message_without_question(monkeypatch):
    expected = IntentClassification(
        repair_message=(
            "My refrigerator is not cooling. "
            "Near Sector 14 market. Tomorrow morning."
        ),
        customer_question="",
        preferred_time="Tomorrow morning",
    )

    class MockClassifier:
        def invoke(self, messages):
            return expected

    monkeypatch.setattr(
        "repairos.agents.intent_detection.get_intent_classifier",
        lambda: MockClassifier(),
    )

    result = classify_customer_intent(
        "My refrigerator is not cooling. "
        "Near Sector 14 market. Tomorrow morning."
    )

    assert result.customer_question == ""
    assert "refrigerator" in result.repair_message.lower()


def test_safety_message_skips_llm(monkeypatch):
    def should_not_run():
        raise AssertionError(
            "Intent classifier must not run for safety messages."
        )

    monkeypatch.setattr(
        "repairos.agents.intent_detection.get_intent_classifier",
        should_not_run,
    )

    result = classify_customer_intent(
        "My refrigerator has a burning smell and smoke."
    )

    assert "burning smell" in result.repair_message.lower()
    assert result.customer_question == ""
