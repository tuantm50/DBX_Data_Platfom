import plotly.express as px
import streamlit as st

from db import check_cards, header, query, t

run_id, _ = header("Security")
st.caption("Only grants and masks are read: each item lists object, privilege and source, never data. Tagging of sensitive columns is on the Governance page.")

check_cards(run_id, ["DS03"], per_row=4, title="Data protection")
sens = query(f"SELECT category, masked FROM {t('audit_sensitive_column')} WHERE run_id = '{run_id}'")
if not sens.empty:
    g = sens.assign(state=sens["masked"].map({True: "masked", False: "not masked"})).groupby(["category", "state"]).size().reset_index(name="columns")
    st.plotly_chart(px.bar(g, x="columns", y="category", color="state", orientation="h", barmode="stack", height=220,
                           color_discrete_map={"masked": "#2E9E6B", "not masked": "#D9534F"}), use_container_width=True)

check_cards(run_id, ["DS02", "DS04", "DS05", "DS06", "DS07"], per_row=5, title="Access")
