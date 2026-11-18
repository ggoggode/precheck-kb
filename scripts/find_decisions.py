"""List 개인정보보호위원회 결정문 (law API target=ppc) matching a keyword, newest first.

The manifest pins each decision by its 결정문일련번호 (`acquisition.id`), because 안건명 is generic
("개인정보보호 법규 위반행위에 대한 시정조치에 관한 건") and one 의안번호 can have several serials.
Use this to find the serial, then add a PIPC_DEC entry to data/sources.yaml.

    set -a; . ./.env; set +a
    .venv/bin/python scripts/find_decisions.py 쿠팡                 # body search (default)
    .venv/bin/python scripts/find_decisions.py 재위탁 --since 2024-01-01 --limit 20
    .venv/bin/python scripts/find_decisions.py 위탁 --title         # 안건명 search

Free API (needs LAW_OC and a registered IP). Prints nothing that contains the key.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingest import manifest  # noqa: E402
from ingest.fetch import FetchError, LawApi, iso, redact  # noqa: E402


def rows(api: LawApi, keyword: str, title: bool) -> list[dict]:
    out, page = [], 1
    while True:
        body = api._get(api.search_url, target="ppc", query=keyword, search=1 if title else 2,
                        display=100, page=page)
        block = body.get("Ppc") or {}
        hits = block.get("ppc") or []
        hits = hits if isinstance(hits, list) else [hits]
        out += hits
        if not hits or len(out) >= int(block.get("totalCnt") or 0):
            return out
        page += 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("keyword")
    p.add_argument("--title", action="store_true", help="search 안건명 instead of the body")
    p.add_argument("--since", help="only decisions on or after this ISO date")
    p.add_argument("--limit", type=int, default=30)
    args = p.parse_args(argv)
    api = LawApi(manifest.load().defaults)
    try:
        found = rows(api, args.keyword, args.title)
    except Exception as e:  # noqa: BLE001 - CLI boundary; never echo the key
        print(f"FAIL {redact(str(e), api)}", file=sys.stderr)
        return 1
    listed = []
    for r in found:
        try:
            date = iso(r.get("의결일") or "")
        except FetchError:
            date = ""
        if args.since and date < args.since:
            continue
        listed.append((date, r.get("결정문일련번호"), " ".join((r.get("의안번호") or "").split()),
                       "".join((r.get("결정구분") or "").split()), r.get("안건명") or ""))
    listed.sort(reverse=True)
    print(f"{len(found)} hits, showing {min(len(listed), args.limit)} (date, 결정문일련번호, 의안번호, 결정구분, 안건명)")
    for date, serial, number, kind, name in listed[:args.limit]:
        print(f"{date or '-':10}  {serial:>6}  {number:18}  {kind:8}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
