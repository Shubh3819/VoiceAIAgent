
from repairos.agents.detail_collection import (
    detect_safety_risk,
    extract_repair_details,
    has_vague_time_preference,
)

from repairos.schemas import Urgency


def test_burning_smell_is_escalated():
    result = extract_repair_details(
        "My refrigerator has a burning smell."
    )

    assert result.requires_human is True
    assert result.urgency == Urgency.EMERGENCY


def test_smoke_is_escalated():
    assert detect_safety_risk(
        "There is smoke coming from my washing machine."
    )


def test_hindi_safety_detection():
    assert detect_safety_risk(
        "Fridge se jalne ki smell aa rahi hai."
    )


def test_empty_message_rejected():
    import pytest

    with pytest.raises(ValueError):
        extract_repair_details("")

def test_vague_time_preference_requires_clarification():
    assert has_vague_time_preference(
        "Come sometime after lunch, maybe."
    )

    assert has_vague_time_preference(
        "I am available in the afternoon."
    )

    assert has_vague_time_preference(
        "Dopahar ke baad aa sakte hain."
    )

    assert not has_vague_time_preference(
        "Tomorrow between 4 PM and 5 PM."
    )