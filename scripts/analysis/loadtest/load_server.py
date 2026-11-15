"""Measurement-only launcher for the /search load test (C): the real app (KB_MODE=real etc. from .env) on 127.0.0.1:8765
with ONE uvicorn worker, like `make run`, plus two timing wrappers that record the embedding API call and every DB round
trip into the existing per-request JSON log line (kb.observability.stage → "stages": {"embed", "db", "retrieve", ...}).
No project code is changed; the wrappers only add stage timings. Log lines go to argv[1] with an epoch timestamp.

Run from the repo root with the shell's OPENAI_API_KEY removed, so the .env key applies (load_dotenv does not override):
  env -u OPENAI_API_KEY .venv/bin/python scripts/analysis/loadtest/load_server.py /tmp/server_requests.log
"""
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env", override=False)
from kb import observability  # noqa: E402
from kb.real import embedder as emb_mod  # noqa: E402
from kb.real import repository as repo_mod  # noqa: E402


def wrap(cls, name, label):
    orig = getattr(cls, name)

    def timed(self, *a, **kw):
        with observability.stage(label):
            return orig(self, *a, **kw)
    setattr(cls, name, timed)


wrap(emb_mod.OpenAIEmbedder, "_call", "embed")   # one HTTPS round trip to the embeddings API per /search
wrap(repo_mod.PgRepository, "_rows", "db")        # every psycopg connect + query (several per /search)

log_path = sys.argv[1]
for h in list(observability.logger.handlers):
    observability.logger.removeHandler(h)
fh = logging.FileHandler(log_path)
fh.setFormatter(logging.Formatter("%(created).3f %(message)s"))
observability.logger.addHandler(fh)

import uvicorn  # noqa: E402
from kb.main import app  # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=8765, workers=1, log_level="warning")
