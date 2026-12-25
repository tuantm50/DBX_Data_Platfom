"""PREVIEW: fix governance gaps found by the audit (description, classification, owner, steward). Writes metadata only."""
import pandas as pd
import streamlit as st

import actions as A
from db import header, query, t

run_id, _ = header("Governance actions (Preview)")
st.warning("**Preview.** This is the only part of the app that changes the platform; every other page is read-only. "
           "Each change is previewed, logged with its old value, and can be undone. Re-run `dp_audit` afterwards to see the score move.")
if A.mode() == "user":
    st.success(f"Changes run as you ({A.user_email()}). Unity Catalog decides what you may change.")
else:
    st.info("User authorization is not enabled for this app, so changes run with the app identity (logged with the name shown by the proxy, if any). "
            "Enable user authorization in the app settings so Unity Catalog checks each person's own rights.")

inv = query(f"SELECT * FROM {t('audit_inventory')} WHERE run_id = '{run_id}' AND in_scope AND table_type = 'TABLE' ORDER BY schema_name, table_name")
inv["fq"] = inv["schema_name"] + "." + inv["table_name"]
st.caption(f"{len(inv)} tables in scope (brz/sil/gld). Gaps below come from the latest audit run.")

tab_desc, tab_class, tab_own, tab_log = st.tabs(["Describe", "Classify sensitive columns", "Owner & steward", "Change log"])


def confirm(kind, obj, old, new, pair):
    do_sql, undo_sql = pair
    st.caption("SQL that will run:")
    st.code(do_sql, language="sql")
    if st.button("Apply", key=f"apply_{kind}_{obj}", type="primary"):
        ok, msg = A.apply(kind, obj, old, new, do_sql, undo_sql)
        (st.success if ok else st.error)(msg)


with tab_desc:
    gap = inv[~inv["has_comment"]]
    st.write(f"**{len(gap)}** tables have no description (check MM01).")
    pick = st.selectbox("Table", gap["fq"].tolist() if len(gap) else [], key="d_tbl")
    if pick:
        s, tb = pick.split(".")
        txt = st.text_area("Description", placeholder="What is this table for, grain, source, refresh cycle", key="d_txt")
        if txt.strip():
            confirm("COMMENT", f"{A.CATALOG}.{pick}", "", txt.strip(), A.table_comment(s, tb, txt.strip(), ""))

with tab_class:
    sens = query(f"SELECT * FROM {t('audit_sensitive_column')} WHERE run_id = '{run_id}' AND NOT tagged ORDER BY schema_name, table_name, column_name")
    st.write(f"**{len(sens)}** sensitive columns have no classification tag (check DS01). The suggested class comes from the column name.")
    if len(sens):
        sens["fq"] = sens["schema_name"] + "." + sens["table_name"] + "." + sens["column_name"]
        pick = st.selectbox("Column", sens["fq"].tolist(), key="c_col")
        row = sens[sens["fq"] == pick].iloc[0]
        guess = row["category"] if row["category"] in A.CLASSES else "Confidential"
        cls = st.selectbox("data_classification", A.CLASSES, index=A.CLASSES.index(guess), key="c_cls")
        confirm("TAG COLUMN", f"{A.CATALOG}.{pick}", "", cls, A.column_tag(row["schema_name"], row["table_name"], row["column_name"], "data_classification", cls))

with tab_own:
    c1, c2 = st.columns(2)
    no_st = inv[~inv["has_steward"]]
    st.write(f"**{len(no_st)}** tables have no steward (DG04). Owner is the Unity Catalog table owner (DG03).")
    pick = st.selectbox("Table", inv["fq"].tolist(), key="o_tbl")
    row = inv[inv["fq"] == pick].iloc[0]
    s, tb = row["schema_name"], row["table_name"]
    st.caption(f"Current owner: {row['table_owner'] or 'none'}  |  steward set: {'yes' if row['has_steward'] else 'no'}")
    what = st.radio("Set", ["Steward (tag data_steward)", "Owner (table owner)"], horizontal=True, key="o_what")
    val = st.text_input("User email or group name", key="o_val")
    if val.strip():
        if what.startswith("Steward"):
            confirm("TAG STEWARD", f"{A.CATALOG}.{pick}", "", val.strip(), A.table_tag(s, tb, "data_steward", val.strip(), ""))
        else:
            confirm("SET OWNER", f"{A.CATALOG}.{pick}", row["table_owner"], val.strip(), A.table_owner(s, tb, val.strip(), row["table_owner"]))

with tab_log:
    try:
        log = query(f"SELECT action_id, ts, user, mode, kind, object, new_value, status, error FROM {A.LOG} ORDER BY ts DESC LIMIT 200")
    except Exception:
        log = pd.DataFrame()
    if log.empty:
        st.caption("No changes yet.")
    else:
        st.dataframe(log, use_container_width=True, hide_index=True)
        ids = log[(log["status"] == "APPLIED") & ~log["kind"].str.startswith("UNDO")]["action_id"].tolist()
        if ids:
            u = st.selectbox("Undo a change", ids, key="u_id")
            if st.button("Undo", key="u_btn"):
                ok, msg = A.undo(u)
                (st.success if ok else st.error)(msg)
