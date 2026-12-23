import plotly.express as px
import streamlit as st

from db import LAYER_COLOR, check_cards, header, query, t

run_id, _ = header("Quality & Architecture")
st.caption("DQ results come from the platform's own etl_dq_result table; the audit never runs rules on the data.")
check_cards(run_id, ["DQ01", "DQ02", "DQ03", "DQ04"], per_row=4, title="Data quality")
check_cards(run_id, ["AR01", "AR02", "AR03"], per_row=3, title="Architecture")

inv = query(f"SELECT layer, table_name, last_altered FROM {t('audit_inventory')} WHERE run_id = '{run_id}' AND in_scope AND table_type = 'TABLE' AND last_altered IS NOT NULL")
if not inv.empty:
    st.subheader("Data freshness: hours since last update")
    run_ts = query(f"SELECT run_ts FROM {t('audit_run')} WHERE run_id = '{run_id}'").iloc[0, 0]
    inv["age_hours"] = (run_ts - inv["last_altered"]).dt.total_seconds() / 3600
    st.plotly_chart(px.box(inv, x="layer", y="age_hours", color="layer", color_discrete_map=LAYER_COLOR, points="all", hover_data=["table_name"]), use_container_width=True)
    st.dataframe(inv.sort_values("age_hours", ascending=False).head(15), use_container_width=True, hide_index=True)
