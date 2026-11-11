"""구현 선택을 한 곳에서 한다. KB_MODE 환경변수(기본 dummy)로 고른다. real = PgRepository + 더미 분류기·작업.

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
        return PgRepository(url, make_embedder(), SearchSettings.from_env())  # KB_SEARCH_* flags, default off
    raise _unsupported()


@cache
def get_classifier() -> Classifier:
    if kb_mode() in ("dummy", "real"):  # v1 real mode swaps only the repository
        from kb.dummy.classifier import FixtureClassifier
        return FixtureClassifier()
    raise _unsupported()


@cache
def get_job_service() -> JobService:
    if kb_mode() in ("dummy", "real"):  # v1 real mode swaps only the repository
        from kb.dummy.jobs import InMemoryJobService
        return InMemoryJobService()
    raise _unsupported()
