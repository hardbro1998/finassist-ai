"""Policy retrieval with LangChain and Oracle vector search.

The policy is split by section (app/chunking.py), embedded with Gemini, and stored in Oracle.
Run `python -m app.ingest` after the database is up, and again after any policy change.
"""

from pathlib import Path

import oracledb
from langchain_core.documents import Document
from langchain_google_genai import GoogleGenerativeAIEmbeddings
from langchain_oracledb.vectorstores import OracleVS

from app.chunking import chunk_policy
from app.config import get_settings
from app.db import get_connection

POLICY_PATH = Path(__file__).resolve().parents[1] / "data" / "policy.md"
TABLE_NAME = "POLICY_CHUNKS"


def _store(conn: oracledb.Connection) -> OracleVS:
    s = get_settings()
    embeddings = GoogleGenerativeAIEmbeddings(model=s.gemini_embedding_model, google_api_key=s.gemini_api_key)
    # OracleVS creates the table if it does not exist
    return OracleVS(client=conn, embedding_function=embeddings, table_name=TABLE_NAME)


def index_policy() -> int:
    chunks = chunk_policy(POLICY_PATH.read_text(encoding="utf-8"))
    texts = [f"Section {c.section}: {c.title}\n{c.text}" for c in chunks]
    metadatas = [{"section": c.section, "title": c.title} for c in chunks]
    with get_connection() as conn:
        store = _store(conn)
        conn.cursor().execute(f"DELETE FROM {TABLE_NAME}")
        store.add_texts(texts=texts, metadatas=metadatas)
        conn.commit()
    return len(chunks)


def retrieve(question: str, k: int | None = None) -> list[Document]:
    k = k or get_settings().retrieval_k
    with get_connection() as conn:
        return _store(conn).similarity_search(question, k=k)


def format_context(docs: list[Document]) -> str:
    if not docs:
        return "(no policy sections found)"
    return "\n\n".join(
        f"[Section {d.metadata.get('section')}: {d.metadata.get('title')}]\n{d.page_content}" for d in docs
    )
