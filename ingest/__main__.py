"""python -m ingest {fetch|parse|chunk|load|all} [--doc CODE] [--sample] [--method M] [--force] [--reembed]"""
import argparse
import os
import sys

from ingest import chunk, fetch, load, manifest, parse

STAGES = ("fetch", "parse", "chunk", "load", "all")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ingest", description="manifest-driven KB ingestion")
    p.add_argument("stage", choices=STAGES)
    p.add_argument("--doc", help="only this doc_code")
    p.add_argument("--sample", action="store_true", help="only entries with in_sample: true")
    p.add_argument("--method", choices=("law_api", "manual_download"), help="only this acquisition method")
    p.add_argument("--force", action="store_true", help="re-fetch even if the raw file exists")
    p.add_argument("--reembed", action="store_true", help="load: re-embed every chunk, not only new/changed")
    args = p.parse_args(argv)

    m = manifest.load()
    sel = {"doc": args.doc, "sample": args.sample, "method": args.method}
    if args.stage == "all":
        if fetch.run(m, force=args.force, **sel):
            return 1
        parse.run(m, **sel)
        if any(r["problems"] for r in chunk.run(m, **sel).values()):
            return 1
        return _load(m, sel, args.reembed)
    if args.stage == "load":
        return _load(m, sel, args.reembed)
    if args.stage == "fetch":
        return 1 if fetch.run(m, doc=args.doc, sample=args.sample, method=args.method, force=args.force) else 0
    if args.stage == "parse":
        parse.run(m, doc=args.doc, sample=args.sample, method=args.method)
        return 0
    if args.stage == "chunk":
        res = chunk.run(m, doc=args.doc, sample=args.sample, method=args.method)
        return 1 if any(r["problems"] for r in res.values()) else 0
    return 2


def _load(m, sel: dict, reembed: bool) -> int:
    from kb.real.embedder import make_embedder

    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    load.run(m, database_url=url, embedder=make_embedder(), reembed=reembed, **sel)
    return 0


if __name__ == "__main__":
    sys.exit(main())
