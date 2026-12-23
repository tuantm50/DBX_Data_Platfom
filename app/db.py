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
SCORE_MAX = 10          # scores are 0-10; runs stored before the change are 0-5 and are scaled up (see factor)
PASS_AT, WARN_AT = 8.0, 5.0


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
    r = query(f"SELECT * FROM {t('audit_run')} ORDER BY run_ts DESC")
    if "score_max" not in r.columns:
        r["score_max"] = 5
    r["score_max"] = r["score_max"].fillna(5)
    return r


def factor(run_id) -> float:
    """Multiplier that brings a stored score to the 0-10 scale (older runs were stored on 0-5)."""
    r = runs()
    m = r.loc[r["run_id"] == run_id, "score_max"]
    return SCORE_MAX / float(m.iloc[0]) if len(m) else 1.0


def header(title: str):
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
    return "#9AA5B1" if s is None or pd.isna(s) else "#2E9E6B" if s >= PASS_AT else "#F5A623" if s >= WARN_AT else "#D9534F"


def fmt_score(s) -> str:
    return "n/a" if s is None or pd.isna(s) else f"{s:.1f}"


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


def rule_text(kind, target):
    if kind == "pct":
        return f"score = 10 x value / {target:g}%, capped at 10"
    if kind == "count":
        return f"10 when the count is 0, falling in a straight line to 0 at {target:g} or more"
    return "shown for information, not scored"


CARD_HEIGHT = 215   # every check card has the same height on every page


def explain(r, score) -> str:
    """Text of the (?) popover on a check card: what is measured, the rule, a worked example with this run's numbers."""
    lines = [f"**{r.check_id} {r.title}**", f"Weight **{r.weight:g}**, severity **{r.severity}**."]
    if r.kind == "pct":
        lines.append(f"Rule: `score = 10 x value / {r.target:g}%`, capped at 10.")
        if r.value == r.value:
            lines.append(f"This run: 10 x {r.value:.1f} / {r.target:g} = **{fmt_score(score)}**.")
    elif r.kind == "count":
        lines.append(f"Rule: 10 when the count is 0, falling in a straight line to 0 at {r.target:g} or more.")
        if r.value == r.value:
            lines.append(f"This run: count {r.value:.0f} of limit {r.target:g} = **{fmt_score(score)}**.")
    else:
        lines.append("Shown for information, not scored.")
    total = getattr(r, "total", None)
    if total is not None and total == total:
        lines.append(f"Counted over **{int(total):,} {getattr(r, 'unit', None) or 'items'}** (only objects in the audit scope).")
    if isinstance(r.note, str) and r.note:
        lines.append(f"Note: {r.note}")
    lines.append("PASS >= 8, WARN >= 5, FAIL below. All rules: 'How each check is scored' at the bottom of the page.")
    return "\n\n".join(lines)


def check_cards(run_id: str, ids, per_row: int = 4, title: str = None):
    """One card per check (value, score, status, note), ONE findings table for all of them (object, layer, reason; never data),
    and a short table that explains how each check is scored."""
    if title:
        st.subheader(title)
    res = query(f"SELECT * FROM {t('audit_check_result')} WHERE run_id = '{run_id}'")
    fnd = query(f"SELECT check_id, object, layer, reason FROM {t('audit_finding')} WHERE run_id = '{run_id}'")
    res = res[res["check_id"].isin(ids)].set_index("check_id").loc[[i for i in ids if i in set(res["check_id"])]].reset_index()
    k = factor(run_id)
    for i in range(0, len(res), per_row):
        for col, r in zip(st.columns(per_row), res.iloc[i:i + per_row].itertuples()):
            with col, st.container(border=True, height=CARD_HEIGHT):
                sc = None if r.score != r.score else r.score * k
                head, help_ = st.columns([8, 1])
                head.caption(f"{r.check_id}  {r.title}")
                with help_.popover("?"):
                    st.markdown(explain(r, sc))
                st.markdown(f"<span style='font-size:1.8rem;color:{score_color(sc)}'>{fmt_value(r)}</span>", unsafe_allow_html=True)
                total = getattr(r, "total", None)
                if r.kind == "pct" and total is not None and total == total and r.value == r.value:
                    st.caption(f"{round(r.value * total / 100):,} of {int(total):,} {getattr(r, 'unit', None) or 'items'} OK")
                st.caption("info only" if r.status == "INFO" else f"score {fmt_score(sc)} / {SCORE_MAX}  |  {r.status}")
    sub = fnd[fnd["check_id"].isin(ids)]
    if not sub.empty:
        counts = sub.groupby("check_id").size()
        pick = st.multiselect("Show findings for", [f"{c} ({n})" for c, n in counts.items()], default=[f"{c} ({n})" for c, n in counts.items()],
                              key=f"findings_{'_'.join(ids)}")
        keep = {p.split(" ")[0] for p in pick}
        st.dataframe(sub[sub["check_id"].isin(keep)], use_container_width=True, hide_index=True)
    with st.expander("How each check is scored"):
        tbl = res[["check_id", "title", "target", "kind", "weight", "severity"]].copy()
        tbl["rule"] = [rule_text(k_, tg) for k_, tg in zip(tbl["kind"], tbl["target"])]
        st.dataframe(tbl[["check_id", "title", "rule", "weight", "severity"]], use_container_width=True, hide_index=True)
        st.caption(f"Thresholds: PASS >= {PASS_AT:g}, WARN >= {WARN_AT:g}, FAIL below. The area score is the weighted average of its checks "
                   f"(weight above). NOT_AVAILABLE and INFO checks are left out.")
