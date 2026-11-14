"""구현 선택을 한 곳에서 한다. KB_MODE 환경변수(기본 dummy)로 저장소와 적재 job 서비스를 고른다. real = PgRepository + RealJobService(법령 동기화 실제, 문서 업로드는 고정 예시).
분류기는 CLASSIFIER_MODE(기본 dummy)로 따로 고른다: llm = CLASSIFY_VERSION(기본 v2 = LLMClassifierV2 + 판정표, v1.1 = LLMClassifier).
CLASSIFY_MODEL 필수, 근거 본문은 KB_MODE 저장소에서 조회.

실제 구현을 추가하면 아래 세 함수에 분기만 추가한다. 라우터·schemas·계약 테스트는 바꾸지 않는다.
"""
import os
from functools import cache

from kb.ports import Classifier, EvidenceRepository, JobService


def kb_mode() -> str:
    return os.environ.get("KB_MODE", "dummy")


def _unsupported() -> RuntimeError:
    return RuntimeError(f"KB_MODE={kb_mode()!r} has no implementation yet (supported: dummy, real)")


@cache
def get_repository() -> EvidenceRepository:
    if kb_mode() == "dummy":
        from kb.dummy.repository import FixtureRepository
        return FixtureRepository()
    if kb_mode() == "real":
        from kb.real.embedder import make_embedder
        from kb.real.repository import PgRepository
        from kb.real.search_flags import SearchSettings
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise RuntimeError("KB_MODE=real needs DATABASE_URL")
        return PgRepository(url, make_embedder(), SearchSettings.from_env())  # KB_SEARCH_* overrides; default = search v3
    raise _unsupported()


def classifier_mode() -> str:
    return os.environ.get("CLASSIFIER_MODE", "dummy")


@cache
def get_classifier() -> Classifier:
    if kb_mode() not in ("dummy", "real"):
        raise _unsupported()
    if classifier_mode() == "dummy":
        from kb.dummy.classifier import FixtureClassifier
        return FixtureClassifier()
    if classifier_mode() == "llm":
        from kb.real.llm import make_chat
        version = os.environ.get("CLASSIFY_VERSION", "v2")
        if version == "v2":  # decision table kb/real/classify_rules.yaml, validated here (startup)
            from kb.real.classifier_v2 import LLMClassifierV2
            return LLMClassifierV2(make_chat(), get_repository())
        if version == "v1.1":
            from kb.real.classifier import LLMClassifier
            return LLMClassifier(make_chat(), get_repository())
        raise RuntimeError(f"CLASSIFY_VERSION={version!r} is not supported (supported: v2, v1.1)")
    raise RuntimeError(f"CLASSIFIER_MODE={classifier_mode()!r} is not supported (supported: dummy, llm)")


@cache
def get_job_service() -> JobService:
    if kb_mode() == "dummy":
        from kb.dummy.jobs import InMemoryJobService
        return InMemoryJobService()
    if kb_mode() == "real":  # law_sync real (kb.ingest_jobs + worker thread); document upload stays the fixed sample
        from kb.real.jobs import RealJobService
        url = os.environ.get("DATABASE_URL")
        if not url:
            raise RuntimeError("KB_MODE=real needs DATABASE_URL")
        return RealJobService(url)
    raise _unsupported()
