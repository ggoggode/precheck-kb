"""slot_compat: part 2's 2026-11-18 extension slots → the slots the decision table and the search mapping read."""
import json
from pathlib import Path

import pytest

from kb.real.slot_compat import effective_slots

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("slots", "storage"), [
    ({"storage_location": "domestic", "ai_training": "no"}, "domestic_no_train"),
    ({"storage_location": "foreign", "ai_training": "no"}, "foreign"),
    ({"storage_location": "foreign"}, "foreign"),
    ({"ai_training": "yes"}, "ai_training"),
    ({"storage_location": "domestic", "ai_training": "yes"}, "ai_training"),
    ({"storage_location": "foreign", "ai_training": "yes"}, "foreign"),  # single-valued: the cross-border fact wins
    ({"storage_location": "foreign", "ai_training": "yes", "counterparty": "foreign_vendor"}, "ai_training"),
    ({"storage_location": "domestic"}, None),                # partial: stays undetermined
    ({"storage_location": "unknown", "ai_training": "unknown"}, None),
    ({"storage": "unknown", "storage_location": "foreign"}, "foreign"),
    ({"storage": "domestic_no_train", "storage_location": "foreign"}, "domestic_no_train"),  # a stated storage is kept
])
def test_storage_is_derived_only_when_undetermined(slots, storage):
    out = effective_slots(slots)
    assert (out.get("storage") if storage else out.get("storage") in (None, "unknown")) == (storage or True)


def test_none_counterparty_with_a_named_or_typed_counterparty_becomes_undetermined():
    assert effective_slots({"counterparty": "none", "counterparty_name": "판매자"})["counterparty"] is None
    assert effective_slots({"counterparty": "none", "counterparty_relation": "seller"})["counterparty"] is None
    assert effective_slots({"counterparty": "none"})["counterparty"] == "none"            # a plain "안 넘김" stays
    assert effective_slots({"counterparty": "none", "counterparty_name": "  "})["counterparty"] == "none"
    assert effective_slots({"counterparty": "none", "counterparty_relation": "unknown"})["counterparty"] == "none"
    assert effective_slots({"counterparty": "internal_dept", "counterparty_name": "신사업팀"})["counterparty"] == "internal_dept"


def test_input_is_not_modified_and_empty_stays_empty():
    slots = {"counterparty": "none", "counterparty_name": "x", "ai_training": "yes"}
    out = effective_slots(slots)
    assert slots == {"counterparty": "none", "counterparty_name": "x", "ai_training": "yes"} and out is not slots
    assert effective_slots(None) is None and effective_slots({}) == {}


@pytest.mark.parametrize("name", ["classify_gold.jsonl", "classify_holdout.jsonl"])
def test_no_op_on_every_existing_eval_item(name):
    """The eval sets predate the new slots: their prompts and table decisions must not change."""
    path = ROOT / "data" / "eval" / name
    items = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert items and all(effective_slots(g["slots"]) == g["slots"] for g in items)


def test_no_op_on_shared_fixture_requests():
    for path in sorted((ROOT / "tests" / "fixtures" / "shared").glob("*.json")):
        slots = json.loads(path.read_text(encoding="utf-8"))["request"].get("slots")
        assert effective_slots(slots) == slots, path.name
