"""Create tables and index the policy into Oracle vector search.

    python -m app.ingest

Run again after any change to data/policy.md.
"""

from app import rag
from app.db import init_db


if __name__ == "__main__":
    init_db()
    count = rag.index_policy()
    print(f"Indexed {count} policy chunks")
