"""Tiny SQL migration runner (no Alembic).

Applies db/migrations/NNN_*.sql in order, each in its own transaction, and records it in
public.schema_migrations. {{EMBED_DIM}} in a file is replaced with the EMBED_DIM env var.

    python -m db.migrate                # uses DATABASE_URL
    python -m db.migrate --database-url postgresql://...
"""
import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"
FILENAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
HNSW_MAX_DIM = 2000  # pgvector HNSW limit for the vector type

TRACKING_DDL = """
CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version    text PRIMARY KEY,
    name       text NOT NULL,
    checksum   text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


@dataclass(frozen=True)
class Migration:
    version: str
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


def embed_dim() -> int:
    raw = os.environ.get("EMBED_DIM")
    if not raw:
        raise SystemExit("EMBED_DIM is not set")
    dim = int(raw)
    if not 0 < dim <= HNSW_MAX_DIM:
        raise SystemExit(f"EMBED_DIM={dim} must be in 1..{HNSW_MAX_DIM} (HNSW index limit)")
    return dim


def render(sql: str, dim: int) -> str:
    return sql.replace("{{EMBED_DIM}}", str(dim))


def discover(directory: Path = MIGRATIONS_DIR, dim: int | None = None) -> list[Migration]:
    """Migration files sorted by version. Rejects bad names and duplicate versions."""
    dim = embed_dim() if dim is None else dim
    found: dict[str, Migration] = {}
    for path in sorted(directory.glob("*.sql")):
        m = FILENAME.match(path.name)
        if not m:
            raise ValueError(f"bad migration filename: {path.name} (want NNN_name.sql)")
        version = m.group(1)
        if version in found:
            raise ValueError(f"duplicate migration version {version}: {found[version].name}, {path.name}")
        found[version] = Migration(version, path.name, render(path.read_text(), dim))
    return [found[v] for v in sorted(found)]


def to_psycopg_url(url: str) -> str:
    """Accept SQLAlchemy-style URLs (postgresql+psycopg://) too."""
    return re.sub(r"^postgresql\+\w+://", "postgresql://", url)


def migrate(database_url: str, migrations: list[Migration] | None = None, out=sys.stdout) -> list[str]:
    """Apply pending migrations. Returns the versions applied in this run."""
    import psycopg

    migrations = discover() if migrations is None else migrations
    applied_now: list[str] = []
    with psycopg.connect(to_psycopg_url(database_url), autocommit=True) as conn:
        conn.execute(TRACKING_DDL)
        done = dict(conn.execute("SELECT version, checksum FROM public.schema_migrations").fetchall())
        for mig in migrations:
            if mig.version in done:
                if done[mig.version] != mig.checksum:
                    print(f"WARNING {mig.name} changed after it was applied (or EMBED_DIM changed); "
                          "write a new migration instead of editing it", file=out)
                continue
            with conn.transaction():
                conn.execute(mig.sql)
                conn.execute(
                    "INSERT INTO public.schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
                    (mig.version, mig.name, mig.checksum),
                )
            applied_now.append(mig.version)
            print(f"applied {mig.name}", file=out)
    if not applied_now:
        print("up to date", file=out)
    return applied_now


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    args = parser.parse_args(argv)
    if not args.database_url:
        raise SystemExit("DATABASE_URL is not set (or pass --database-url)")
    migrate(args.database_url)


if __name__ == "__main__":
    main()
