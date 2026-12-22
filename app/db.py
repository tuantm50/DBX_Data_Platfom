"""Read-only access to the audit tables (etl.audit_*) through the SQL warehouse. Never touches customer data."""
import os

import pandas as pd
import streamlit as st
from databricks import sql
from databricks.sdk.core import Config

CATALOG = os.getenv("AUDIT_CATALOG", "workspace")
SCHEMA = os.getenv("AUDIT_SCHEMA", "etl")
LAYER_COLOR = {"BRZ": "#B87333", "SIL": "#9AA5B1", "GLD": "#E6B422", "ALL": "#1F5BB5", "UNCLASSIFIED": "#C9CED6"}
LAYER_ORDER = ["BRZ", "SIL", "GLD", "UNCLASSIFIED"]


@st.cache_resource
def _conn():
    cfg = Config()   # app service principal in Databricks Apps; profile/env when running locally
    return sql.connect(server_hostname=cfg.host, http_path=f"/sql/1.0/warehouses/{os.getenv('DATABRICKS_WAREHOUSE_ID')}",
                       credentials_provider=lambda: cfg.authenticate)


@st.cache_data(ttl=300, show_spinner=False)
def query(statement: str) -> pd.DataFrame:
    with _conn().cursor() as cur:
        cur.execute(statement)
        return cur.fetchall_arrow().to_pandas()


def t(name: str) -> str:
    return f"{CATALOG}.{SCHEMA}.{name}"


def runs() -> pd.DataFrame:
    """All audit runs, newest first."""
    return query(f"SELECT run_id, run_ts, overall_score, n_checks, n_not_available, n_findings FROM {t('audit_run')} ORDER BY run_ts DESC")


def latest_run_id():
    r = runs()
    return None if r.empty else r.iloc[0]["run_id"]


def header(title: str):
    st.set_page_config(page_title=f"Data Audit - {title}", layout="wide")
    st.title(title)
    try:
        r = runs()
    except Exception as e:
        st.error(f"Cannot read audit tables ({type(e).__name__}). Run job dp_audit first and grant the app access to {CATALOG}.{SCHEMA}.")
        st.code(str(e)[:600])   # shows TABLE_OR_VIEW_NOT_FOUND (no run yet) vs PERMISSION_DENIED (grant missing)
        st.stop()
    if r.empty:
        st.warning("No audit run yet. Run the dp_audit job.")
        st.stop()
    st.caption(f"Last audit run: {r.iloc[0]['run_ts']}  |  run {r.iloc[0]['run_id']}  |  metadata only, no customer data is read")
    return r.iloc[0]["run_id"], (r.iloc[1]["run_id"] if len(r) > 1 else None)


def score_color(s):
    return "#9AA5B1" if s is None or pd.isna(s) else "#2E9E6B" if s >= 4 else "#F5A623" if s >= 2.5 else "#D9534F"


def fmt_bytes(b):
    if b is None or pd.isna(b): return "n/a"
    b = float(b)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or u == "TB": return f"{b:.0f} {u}" if u == "B" else f"{b:.1f} {u}"
        b /= 1024


def fmt_value(r):
    if r.value != r.value: return "n/a"
    if r.kind == "pct": return f"{r.value:.1f}%"
    return f"{r.value:,.2f}" if r.kind == "info" else f"{r.value:.0f}"


def check_cards(run_id: str, ids, per_row: int = 4):
    """Cards (value, score, status, note) for the given check ids, with an expander of findings (object, layer, reason; never data)."""
    res = query(f"SELECT * FROM {t('audit_check_result')} WHERE run_id = '{run_id}'")
    fnd = query(f"SELECT check_id, object, layer, reason FROM {t('audit_finding')} WHERE run_id = '{run_id}'")
    res = res[res["check_id"].isin(ids)].sort_values("check_id")
    for i in range(0, len(res), per_row):
        cols = st.columns(per_row)
        for col, r in zip(cols, res.iloc[i:i + per_row].itertuples()):
            with col, st.container(border=True):
                st.caption(f"{r.check_id}  {r.title}")
                st.markdown(f"<span style='font-size:1.8rem;color:{score_color(r.score)}'>{fmt_value(r)}</span>", unsafe_allow_html=True)
                st.caption("info only" if r.status == "INFO" else f"score {'n/a' if r.score != r.score else f'{r.score:.1f}'} / 5  |  {r.status}")
                if r.note: st.caption(f"Note: {r.note}")
    for r in res.itertuples():
        sub = fnd[fnd["check_id"] == r.check_id].drop(columns="check_id")
        if not sub.empty:
            with st.expander(f"{r.check_id} {r.title}: {len(sub)} items"):
                st.dataframe(sub, use_container_width=True, hide_index=True)
