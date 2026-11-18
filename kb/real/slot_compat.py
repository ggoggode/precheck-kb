"""Slots as the rules read them: a compatibility step for part 2's slot schema of 2026-11-18 (main 9e95d22).

Part 2 added six slots for part 3 (READ-ONLY MIRROR, like slot_glossary; never extend it here):
  counterparty_name, sub_vendor_name, purpose_detail (free text), storage_location (domestic | foreign | unknown),
  ai_training (yes | no | unknown), counterparty_relation (vendor | sub_vendor | seller | third_party | unknown)
and now asks storage_location / ai_training instead of the combined `storage`. The decision table and the search
mapping still read `storage` and `counterparty`, so `effective_slots` fills those two from the new slots. It never
changes a request that carries none of the new slots (every gold item: tests/real/test_slot_compat.py).

1. storage undetermined → derived from storage_location / ai_training. `storage` is single-valued, so when the
   location is foreign AND training is yes one fact has to win: foreign unless counterparty=foreign_vendor already
   carries the cross-border fact (then ai_training).
2. counterparty="none" (안 넘김) although a counterparty is named (counterparty_name) or typed
   (counterparty_relation) → undetermined: the slots contradict each other, and "none" would make the table drop
   every provide/entrust candidate (guard no_transfer_without_counterparty).
The request's own slots are not modified; callers use the returned copy.
"""
from collections.abc import Mapping

from kb.real.slot_glossary import UNDETERMINED

EXTENSION_SLOTS = ("counterparty_name", "sub_vendor_name", "purpose_detail", "storage_location", "ai_training",
                   "counterparty_relation")
COUNTERPARTY_RELATIONS = ("vendor", "sub_vendor", "seller", "third_party")  # a counterparty exists


def derived_storage(slots: Mapping) -> str | None:
    location, training = slots.get("storage_location"), slots.get("ai_training")
    if location == "foreign" and not (training == "yes" and slots.get("counterparty") == "foreign_vendor"):
        return "foreign"
    if training == "yes":
        return "ai_training"
    if location == "domestic" and training == "no":
        return "domestic_no_train"
    return None


def has_counterparty(slots: Mapping) -> bool:
    name = slots.get("counterparty_name")
    return bool(isinstance(name, str) and name.strip()) or slots.get("counterparty_relation") in COUNTERPARTY_RELATIONS


def effective_slots(slots: Mapping | None) -> dict | None:
    if not slots:
        return None if slots is None else dict(slots)
    out = dict(slots)
    if out.get("storage") in UNDETERMINED and (storage := derived_storage(out)):
        out["storage"] = storage
    if out.get("counterparty") == "none" and has_counterparty(out):
        out["counterparty"] = None
    return out
