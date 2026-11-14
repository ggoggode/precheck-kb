"""Startup: .env is read in the lifespan (not at import), never overrides the environment, and logs one line."""
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from kb import deps, main


def test_importing_main_does_not_change_environ():
    """Importing kb.main must not read .env (only the lifespan does). Fresh interpreter, so an earlier import in
    this test session can't hide it; compares os.environ before/after, whatever the calling shell exports."""
    code = ("import os, json; before = dict(os.environ); import kb.main; after = dict(os.environ); "
            "print(json.dumps({k: [before.get(k), after.get(k)] for k in set(before) | set(after) "
            "if before.get(k) != after.get(k)}))")
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], env=dict(os.environ),
                         capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
    assert json.loads(out) == {}, f"importing kb.main changed os.environ: {sorted(json.loads(out))}"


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
    assert line == "startup kb_mode=dummy repository=FixtureRepository classifier=FixtureClassifier jobs=InMemoryJobService"
    assert [r.getMessage() for r in caplog.records if r.name == "kb.startup"] == [line]
    assert os.environ["KB_STARTUP_TEST_SET"] == "from-env"


def test_startup_without_env_file(tmp_path, monkeypatch):
    monkeypatch.setenv("KB_MODE", "dummy")
    assert main.startup(tmp_path / "missing.env").startswith("startup kb_mode=dummy ")


def test_dummy_startup_never_imports_ingest():
    """kb/real/jobs.py imports ingest/ lazily: a KB_MODE=dummy server (import + lifespan + one request) must leave
    ingest and its heavy dependency (pymupdf) out of sys.modules. Fresh interpreter so other tests cannot preload them."""
    code = ("import sys; from fastapi.testclient import TestClient; import kb.main as m\n"
            "with TestClient(m.app) as c:\n    assert c.get('/health').status_code == 200\n"
            "print(sorted(n for n in sys.modules if n == 'ingest' or n.startswith('ingest.') or n in ('pymupdf', 'fitz')))")
    env = {**os.environ, "KB_MODE": "dummy"}
    env.pop("DATABASE_URL", None)
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parents[1], env=env,
                         capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
    assert out == "[]", f"dummy startup imported: {out}"
