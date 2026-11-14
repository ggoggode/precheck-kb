"""Human tags (data/tags/{doc}.yaml via Tagger) and the search core file (data/tags/core.yaml via load_core)."""
from pathlib import Path

import pytest
import yaml

from ingest.tag import Tagger
from kb.real import search_flags
from schemas import Party, ProcessingType


def write_tags(tmp_path: Path, doc: str, data: dict) -> Path:
    (tmp_path / f"{doc}.yaml").write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return tmp_path


def test_missing_tag_file_gives_manifest_defaults_only(tmp_path):
    t = Tagger("PIPA", {"processing_types": ["provide"]}, tmp_path)
    assert t.tags("PIPA:17", "PIPA:17@v1") == {"processing_types": ["provide"], "obligated_parties": [], "outcome": None}
    assert Tagger("PIPA", None, tmp_path).tags("PIPA:17") == {"processing_types": [], "obligated_parties": [], "outcome": None}


def test_file_defaults_override_manifest_defaults(tmp_path):
    d = write_tags(tmp_path, "SPAM", {"defaults": {"processing_types": ["ad_message"], "obligated_parties": ["all"]}})
    t = Tagger("SPAM", {"processing_types": ["provide"]}, d)
    assert t.tags("SPAM:1-1") == {"processing_types": ["ad_message"], "obligated_parties": ["all"], "outcome": None}


def test_paragraph_key_overrides_article_key_field_by_field(tmp_path):
    d = write_tags(tmp_path, "PIPA", {"by_key": {
        "PIPA:26": {"processing_types": ["entrust"], "obligated_parties": ["entruster"]},
        "PIPA:26:5": {"obligated_parties": ["entrustee"]},          # overrides party, keeps the article's types
        "PIPA:26:6": {"processing_types": ["re_entrust"]},           # overrides types, keeps the article's party
        "PIPA:18:4": {"processing_types": []},                        # explicit [] overrides
        "PIPA:18": {"processing_types": ["extra_purpose"], "obligated_parties": ["provider"]},
    }})
    t = Tagger("PIPA", None, d)
    assert t.tags("PIPA:26", "PIPA:26", "PIPA:26@v1") == {"processing_types": ["entrust"], "obligated_parties": ["entruster"], "outcome": None}
    assert t.tags("PIPA:26", "PIPA:26:5", "PIPA:26:5@v1") == {"processing_types": ["entrust"], "obligated_parties": ["entrustee"], "outcome": None}
    assert t.tags("PIPA:26", "PIPA:26:6", "PIPA:26:6@v1") == {"processing_types": ["re_entrust"], "obligated_parties": ["entruster"], "outcome": None}
    assert t.tags("PIPA:18", "PIPA:18:4", "PIPA:18:4@v1") == {"processing_types": [], "obligated_parties": ["provider"], "outcome": None}
    assert t.tags("PIPA:99", "PIPA:99:1", None)["processing_types"] == []


def test_chunk_id_key_applies_last_and_outcome(tmp_path):
    d = write_tags(tmp_path, "PREC", {"by_key": {"PREC:2016do13263": {"outcome": "violation"},
                                                 "PREC:2016do13263:r03": {"outcome": "case_by_case", "processing_types": ["provide"]}}})
    t = Tagger("PREC", {"processing_types": ["provide", "entrust"]}, d)
    assert t.tags("PREC:2016do13263", "PREC:2016do13263:h1") == {"processing_types": ["provide", "entrust"], "obligated_parties": [], "outcome": "violation"}
    assert t.tags("PREC:2016do13263", "PREC:2016do13263:r03")["outcome"] == "case_by_case"
    assert t.tags("PREC:2016do13263", "PREC:2016do13263:r03")["processing_types"] == ["provide"]


@pytest.mark.parametrize("data, where", [
    ({"by_key": {"PIPA:17": {"processing_types": ["share"]}}}, "PIPA.yaml:PIPA:17"),
    ({"by_key": {"PIPA:17": {"obligated_parties": ["everyone"]}}}, "PIPA.yaml:PIPA:17"),
    ({"defaults": {"outcome": "maybe"}}, "PIPA.yaml"),
])
def test_unknown_tag_values_are_rejected_with_location(tmp_path, data, where):
    d = write_tags(tmp_path, "PIPA", data)
    with pytest.raises(SystemExit, match=where):
        Tagger("PIPA", None, d)


def test_unknown_manifest_default_is_rejected(tmp_path):
    with pytest.raises(SystemExit, match="sources.yaml tag_defaults"):
        Tagger("PIPA", {"processing_types": ["marketing"]}, tmp_path)


# ---------------------------------------------------------------- core.yaml (search v3 core articles)
def test_load_core_reads_sections_and_dedups_reuse_keys(tmp_path):
    p = tmp_path / "core.yaml"
    p.write_text(yaml.safe_dump({"status": "reviewed", "core": {"provide": ["PIPA:17"], "collect_use": ["PIPA:15"]},
                                 "reuse_extra": {"collect_use": ["PIPA_DECREE:14-2", "PIPA:15"]},
                                 "party": {"provide": "provider"}}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    core = search_flags.load_core(p)
    assert core.status == "reviewed" and core.party == {"provide": "provider"}
    assert core.keys_for("collect_use", reuse=False) == ["PIPA:15"]
    assert core.keys_for("collect_use", reuse=True) == ["PIPA:15", "PIPA_DECREE:14-2"]
    assert core.keys_for("entrust", reuse=True) == []
    assert core.all_keys == ["PIPA:17", "PIPA:15", "PIPA_DECREE:14-2"]


def test_load_core_tolerates_empty_file(tmp_path):
    p = tmp_path / "empty.yaml"
    p.write_text("", encoding="utf-8")
    core = search_flags.load_core(p)
    assert core.core == {} and core.reuse_extra == {} and core.party == {} and core.status == "draft"


KEY = r"^(PIPA|PIPA_DECREE|NETWORK_ACT|NETWORK_DECREE):\d+(-\d+)?(:\d+)?$"


def test_repo_core_yaml_keys_types_and_parties_are_well_formed():
    import re
    core = search_flags.load_core(search_flags.DEFAULT_CORE_PATH)
    types = {p.value for p in ProcessingType}
    parties = {p.value for p in Party}
    for section in (core.core, core.reuse_extra):
        assert set(section) <= types, set(section) - types
        for keys in section.values():
            assert keys and all(re.match(KEY, k) for k in keys), keys
    assert set(core.party) <= types and set(core.party.values()) <= parties
    assert core.status in ("draft", "reviewed")
