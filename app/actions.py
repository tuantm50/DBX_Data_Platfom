"""PREVIEW: governance actions (describe, classify, owner, steward). This is the ONLY module of the app that writes.
Writes run as the signed-in user when Databricks Apps user authorization is on (header X-Forwarded-Access-Token), so Unity Catalog
enforces who may change what. Without it they fall back to the app identity and the page says so. Metadata only, data is never read.
Every change is logged with its old value in etl.audit_action_log, so it can be undone."""
import os
import re
import uuid
from datetime import datetime, timezone

import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

from db import CATALOG, SCHEMA, query, t

CLASSES = ["PII", "PHI", "Confidential", "Internal", "Public"]
ID_RE = re.compile(r"^[A-Za-z0-9_]+$")
LOG = t("audit_action_log")


def ident(x: str) -> str:
    """Identifiers come from the audit tables, but are still validated before they go near SQL."""
    if not ID_RE.match(x or ""):
        raise ValueError(f"Invalid identifier: {x!r}")
    return f"`{x}`"


def lit(x: str) -> str:
    return "'" + (x or "").replace("\\", "\\\\").replace("'", "''") + "'"


def user_token():
    try:
        return st.context.headers.get("x-forwarded-access-token")
    except Exception:
        return None


def user_email() -> str:
    try:
        return st.context.headers.get("x-forwarded-email") or "unknown"
    except Exception:
        return "unknown"


def mode() -> str:
    return "user" if user_token() else "app"


def _write_conn():
    cfg = Config()
    path = f"/sql/1.0/warehouses/{os.getenv('DATABRICKS_WAREHOUSE_ID')}"
    tok = user_token()
    if tok:   # signed-in user: Unity Catalog checks THEIR rights
        return sql.connect(server_hostname=cfg.host, http_path=path, access_token=tok)
    return sql.connect(server_hostname=cfg.host, http_path=path, credentials_provider=lambda: cfg.authenticate)


def tbl(schema: str, table: str) -> str:
    return f"{ident(CATALOG)}.{ident(schema)}.{ident(table)}"


# ---- SQL builders: (do_sql, undo_sql or None) -------------------------------------------------------------------
def table_comment(schema, table, text, old):
    return f"COMMENT ON TABLE {tbl(schema, table)} IS {lit(text)}", f"COMMENT ON TABLE {tbl(schema, table)} IS {lit(old)}"


def table_tag(schema, table, key, value, old):
    do = f"ALTER TABLE {tbl(schema, table)} SET TAGS ({lit(key)} = {lit(value)})"
    undo = f"ALTER TABLE {tbl(schema, table)} SET TAGS ({lit(key)} = {lit(old)})" if old else f"ALTER TABLE {tbl(schema, table)} UNSET TAGS ({lit(key)})"
    return do, undo


def table_owner(schema, table, principal, old):
    q = lambda p: "`" + p.replace("`", "") + "`"
    return f"ALTER TABLE {tbl(schema, table)} SET OWNER TO {q(principal)}", (f"ALTER TABLE {tbl(schema, table)} SET OWNER TO {q(old)}" if old else None)


def column_tag(schema, table, column, key, value):
    return (f"ALTER TABLE {tbl(schema, table)} ALTER COLUMN {ident(column)} SET TAGS ({lit(key)} = {lit(value)})",
            f"ALTER TABLE {tbl(schema, table)} ALTER COLUMN {ident(column)} UNSET TAGS ({lit(key)})")


# ---- execution and log -------------------------------------------------------------------------------------------
def ensure_log():
    with _write_conn() as c, c.cursor() as cur:
        cur.execute(f"CREATE TABLE IF NOT EXISTS {LOG} (action_id STRING, ts TIMESTAMP, user STRING, mode STRING, kind STRING, object STRING, "
                    f"old_value STRING, new_value STRING, sql STRING, undo_sql STRING, status STRING, error STRING)")


def apply(kind: str, obj: str, old, new, do_sql: str, undo_sql):
    """Runs one change, logs it, returns (ok, message)."""
    aid, ts = str(uuid.uuid4())[:8], datetime.now(timezone.utc)
    status, err = "APPLIED", None
    try:
        ensure_log()
        with _write_conn() as c, c.cursor() as cur:
            cur.execute(do_sql)
    except Exception as e:
        status, err = "FAILED", str(e)[:500]
    try:
        with _write_conn() as c, c.cursor() as cur:
            cur.execute(f"INSERT INTO {LOG} VALUES ({lit(aid)}, current_timestamp(), {lit(user_email())}, {lit(mode())}, {lit(kind)}, {lit(obj)}, "
                        f"{lit(old or '')}, {lit(new or '')}, {lit(do_sql)}, {lit(undo_sql or '')}, {lit(status)}, {lit(err or '')})")
    except Exception as e:
        err = (err or "") + f" | log write failed: {str(e)[:200]}"
    query.clear()
    return status == "APPLIED", (f"Done ({aid}). Re-run dp_audit to see the score change." if status == "APPLIED" else f"Failed: {err}")


def undo(action_id: str):
    df = query(f"SELECT undo_sql, object, kind FROM {LOG} WHERE action_id = {lit(action_id)} AND status = 'APPLIED'")
    if df.empty or not df.iloc[0]["undo_sql"]:
        return False, "Nothing to undo for this action."
    r = df.iloc[0]
    return apply("UNDO " + r["kind"], r["object"], None, None, r["undo_sql"], None)
