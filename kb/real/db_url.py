"""DATABASE_URL normalization shared by the runtime (kb/) and the migration runner (db/).

Lives under kb/ because the Docker image ships only kb/ and schemas/; db/ and ingest/ are dev/ops tools.
"""
import re


def to_psycopg_url(url: str) -> str:
    """Accept SQLAlchemy-style URLs (postgresql+psycopg://) too."""
    return re.sub(r"^postgresql\+\w+://", "postgresql://", url)
