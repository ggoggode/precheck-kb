"""Integration tests (marker `db`) against a real Postgres+pgvector.

They use a separate database, never the dev one: TEST_DATABASE_URL, or DATABASE_URL with the
database name suffixed `_test` (created if missing). Run with `make test-db` after `make db-up`.
Every test module here sets `pytestmark = pytest.mark.db`.
"""
import os
import re

import pytest

from db import migrate


def _test_url() -> str:
    if url := os.environ.get("TEST_DATABASE_URL"):
        return migrate.to_psycopg_url(url)
    base = os.environ.get("DATABASE_URL")
    if not base:
        pytest.fail("DATABASE_URL / TEST_DATABASE_URL not set (run via `make test-db`)")
    return re.sub(r"/([^/?]+)(\?.*)?$", r"/\1_test\2", migrate.to_psycopg_url(base))


@pytest.fixture(scope="session")
def db_url() -> str:
    import psycopg
    from psycopg import sql

    url = _test_url()
    admin = re.sub(r"/[^/?]+(\?.*)?$", r"/postgres\1", url)
    name = re.search(r"/([^/?]+)(\?.*)?$", url).group(1)
    try:
        with psycopg.connect(admin, autocommit=True, connect_timeout=3) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    except psycopg.OperationalError as e:
        pytest.fail(f"cannot reach Postgres for integration tests ({e}); run `make db-up`")
    return url


@pytest.fixture
def fresh_db(db_url):
    """Empty test database: kb schema and migration history dropped."""
    import psycopg

    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS kb CASCADE")
        conn.execute("DROP TABLE IF EXISTS public.schema_migrations")
    return db_url
