"""Oracle connection, schema setup and small query helpers. All SQL uses bind variables."""

import logging
import time
from pathlib import Path

import oracledb

from app.config import get_settings

log = logging.getLogger(__name__)
SCHEMA_FILE = Path(__file__).with_name("schema.sql")
ORA_NAME_ALREADY_USED = 955


def get_connection() -> oracledb.Connection:
    s = get_settings()
    return oracledb.connect(user=s.db_user, password=s.db_password, dsn=s.db_dsn)


def init_db(retries: int = 60, delay_seconds: int = 5) -> None:
    """Create tables if they do not exist. Waits for the Oracle container to become ready."""
    statements = [s.strip() for s in SCHEMA_FILE.read_text().split(";") if s.strip()]
    for attempt in range(1, retries + 1):
        try:
            with get_connection() as conn:
                cur = conn.cursor()
                for stmt in statements:
                    try:
                        cur.execute(stmt)
                    except oracledb.DatabaseError as exc:
                        (error,) = exc.args
                        if error.code != ORA_NAME_ALREADY_USED:
                            raise
                conn.commit()
            log.info("Database schema is ready")
            return
        except oracledb.DatabaseError as exc:
            log.warning("Database not ready (attempt %d of %d): %s", attempt, retries, exc)
            time.sleep(delay_seconds)
    raise RuntimeError("Could not connect to the database after several attempts")


def fetch_all(conn: oracledb.Connection, sql: str, params: dict | None = None) -> list[dict]:
    cur = conn.cursor()
    cur.execute(sql, params or {})
    columns = [d[0].lower() for d in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


def fetch_one(conn: oracledb.Connection, sql: str, params: dict | None = None) -> dict | None:
    rows = fetch_all(conn, sql, params)
    return rows[0] if rows else None


def write_audit(conn: oracledb.Connection, user: str, action: str, details: str) -> None:
    conn.cursor().execute(
        "INSERT INTO audit_log (user_name, action, details) VALUES (:user_name, :action, :details)",
        {"user_name": user[:100], "action": action[:50], "details": details[:2000]},
    )
