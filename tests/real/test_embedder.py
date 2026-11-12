import math

import pytest

from kb.ports import Embedder
from kb.real.embedder import FakeEmbedder


def cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))  # vectors are unit length


def test_implements_port():
    e: Embedder = FakeEmbedder(64)
    assert e.dim == 64 and e.model == "fake-ngram-64"


def test_deterministic_across_instances():
    text = "경품 이벤트 응모자 정보를 제휴 카드사에 제공"
    assert FakeEmbedder(128).embed([text]) == FakeEmbedder(128).embed([text])


@pytest.mark.parametrize("text", ["개인정보의 제3자 제공", "", " ", "a"])
def test_dim_and_unit_norm(text):
    [v] = FakeEmbedder(256).embed([text])
    assert len(v) == 256
    assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-9)


def test_batch_matches_single():
    e = FakeEmbedder(64)
    texts = ["개인정보 수집", "광고성 정보 전송"]
    assert e.embed(texts) == [e.embed([t])[0] for t in texts]


def test_lexical_overlap_scores_higher():
    e = FakeEmbedder(512)
    q, near, far = e.embed([
        "개인정보를 제3자에게 제공할 때 동의",
        "개인정보처리자는 정보주체의 동의를 받아 개인정보를 제3자에게 제공할 수 있다",
        "영리목적의 광고성 정보를 전자적 전송매체로 전송하려면",
    ])
    assert cos(q, near) > cos(q, far)


def test_rejects_bad_dim():
    with pytest.raises(ValueError):
        FakeEmbedder(0)
