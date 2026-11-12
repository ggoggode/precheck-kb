"""The contract suite (tests/contract) re-run with KB_MODE=real's repository (PgRepository on the test DB)."""
import pytest

from tests.contract.test_api import *  # noqa: F401,F403  (re-collect every contract test here)

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True, scope="module")
def _real_repo(db_url, tmp_path_factory):
    from kb.deps import get_repository
    from kb.main import app
    from tests.integration.real_kb import load_fixture_kb

    repo = load_fixture_kb(db_url, tmp_path_factory.mktemp("kb_contract"))
    app.dependency_overrides[get_repository] = lambda: repo
    yield
    app.dependency_overrides.pop(get_repository, None)
