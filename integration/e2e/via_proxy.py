"""Run a part 1 entry point with its OpenAI calls sent to the budget proxy — no repository code is changed.

kb.real.llm.OpenAIChat.URL and kb.real.embedder.OpenAIEmbedder.URL are class attributes; this launcher points them
at $OPENAI_PROXY_URL (e.g. http://127.0.0.1:8900) and then runs the target as if it had been started directly.

    OPENAI_PROXY_URL=http://127.0.0.1:8900 .venv/bin/python integration/e2e/via_proxy.py uvicorn kb.main:app --port 8000 --workers 1
    OPENAI_PROXY_URL=http://127.0.0.1:8900 .venv/bin/python integration/e2e/via_proxy.py scripts/eval_e2e.py --online …
Part 2 needs no launcher: export OPENAI_API_BASE=$OPENAI_PROXY_URL/v1 (langchain-openai reads it).
"""
import os
import runpy
import sys

sys.path.insert(0, os.getcwd())
proxy = os.environ.get("OPENAI_PROXY_URL", "").rstrip("/")
if not proxy:
    raise SystemExit("OPENAI_PROXY_URL is not set: refusing to run without the budget proxy")

import kb.real.embedder as _embedder  # noqa: E402
import kb.real.llm as _llm  # noqa: E402

_llm.OpenAIChat.URL = proxy + "/v1/chat/completions"
_embedder.OpenAIEmbedder.URL = proxy + "/v1/embeddings"

target, sys.argv = sys.argv[1], sys.argv[1:]
if target.endswith(".py"):
    runpy.run_path(target, run_name="__main__")
else:
    runpy.run_module(target, run_name="__main__", alter_sys=True)
