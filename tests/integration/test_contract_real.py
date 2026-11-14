"""The contract suite (tests/contract) re-run with KB_MODE=real's repository (PgRepository on the test DB)."""
import pytest

from tests.contract.test_api import *  # noqa: F401,F403  (re-collect every contract test here)

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True, scope="module")
def _real_repo(db_url, tmp_path_factory):
    from kb.deps import get_repository
    from kb.main import app
    from tests.integration.real_kb import load_fixture_kb

    from kb.deps import get_job_service
    from kb.real.jobs import RealJobService
    from tests.integration.test_jobs_real import RecordedApi, build_manifest

    repo = load_fixture_kb(db_url, tmp_path_factory.mktemp("kb_contract"))
    tmp = tmp_path_factory.mktemp("kb_jobs")
    jobs = RealJobService(db_url, manifest=build_manifest(tmp / "raw"), data_dir=tmp, tags_dir=tmp / "tags", api_factory=RecordedApi().law_api,
                          embedder_factory=lambda: repo.embedder, excludes=set(), run_inline=True)
    app.dependency_overrides[get_repository] = lambda: repo
    app.dependency_overrides[get_job_service] = lambda: jobs
    yield
    app.dependency_overrides.pop(get_repository, None)
    app.dependency_overrides.pop(get_job_service, None)
