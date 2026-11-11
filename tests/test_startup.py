"""Startup: .env is read in the lifespan (not at import), never overrides the environment, and logs one line."""
import logging
import os

from kb import deps, main


def test_importing_main_does_not_read_dotenv():
    # tests import kb.main; the repo .env (e.g. KB_MODE=real) must not leak into the test run
    assert os.environ.get("KB_MODE", "dummy") == "dummy"


def test_startup_loads_env_without_override_and_logs_line(tmp_path, monkeypatch, caplog):
    env = tmp_path / ".env"
    env.write_text("KB_STARTUP_TEST_NEW=from-file\nKB_STARTUP_TEST_SET=from-file\n", encoding="utf-8")
    monkeypatch.setenv("KB_STARTUP_TEST_SET", "from-env")
    monkeypatch.delenv("KB_STARTUP_TEST_NEW", raising=False)
    monkeypatch.setenv("KB_MODE", "dummy")
    deps.get_repository.cache_clear()
    try:
        with caplog.at_level(logging.INFO, logger="kb.startup"):
            line = main.startup(env)
    finally:
        os.environ.pop("KB_STARTUP_TEST_NEW", None)
        deps.get_repository.cache_clear()
    assert line == "startup kb_mode=dummy repository=FixtureRepository"
    assert [r.getMessage() for r in caplog.records if r.name == "kb.startup"] == [line]
    assert os.environ["KB_STARTUP_TEST_SET"] == "from-env"


def test_startup_without_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("KB_MODE", "dummy")
    assert main.startup(tmp_path / "missing.env").startswith("startup kb_mode=dummy ")
