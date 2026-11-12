"""Write the OpenAPI snapshot `openapi.json` (repo root) from the FastAPI app, or check that it is current.

The snapshot is the tracked contract document other parts can read without running the server.
tests/test_openapi_snapshot.py fails when the file is stale; regenerate with `make openapi`.

usage: .venv/bin/python scripts/export_openapi.py [--check]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "openapi.json"


def render() -> str:
    from kb.main import app  # noqa: E402  (no .env is read at import; the schema does not depend on KB_MODE)
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 if openapi.json differs from the app (no write)")
    args = ap.parse_args(argv)
    text = render()
    if args.check:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print("openapi.json is stale: run `make openapi`", file=sys.stderr)
            return 1
        print("openapi.json is current")
        return 0
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
