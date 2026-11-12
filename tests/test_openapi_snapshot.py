"""openapi.json (tracked snapshot) must equal what the app serves. Regenerate with `make openapi`."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _export_module():
    spec = importlib.util.spec_from_file_location("export_openapi", ROOT / "scripts" / "export_openapi.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_openapi_snapshot_is_current():
    mod = _export_module()
    snapshot = ROOT / "openapi.json"
    assert snapshot.exists(), "openapi.json missing: run `make openapi`"
    assert snapshot.read_text(encoding="utf-8") == mod.render(), "openapi.json is stale: run `make openapi`"


def test_openapi_snapshot_has_no_422_and_all_endpoints():
    import json
    schema = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    paths = {(m, p) for p, ops in schema["paths"].items() for m in ops}
    assert ("post", "/search") in paths and ("post", "/classify") in paths and ("get", "/health") in paths
    assert len(paths) == 10
    assert all("422" not in op.get("responses", {}) for ops in schema["paths"].values() for op in ops.values())
    assert "502" in schema["paths"]["/classify"]["post"]["responses"]
