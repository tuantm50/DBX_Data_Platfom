import plotly.express as px
import streamlit as st

from db import check_cards, header, query, t

run_id, _ = header("Access and security")
st.caption("Only grants, tags and masks are read: each item lists object, privilege and source, never data.")
check_cards(run_id, ["DS01", "DS03", "DS02", "DS04", "DS05", "DS06", "DS07"])

sens = query(f"SELECT * FROM {t('audit_sensitive_column')} WHERE run_id = '{run_id}'")
if not sens.empty:
    st.subheader("Sensitive columns: protection status")
    sens["protection"] = sens.apply(lambda r: "masked" if r["masked"] else ("tagged, not masked" if r["tagged"] else "no tag, no mask"), axis=1)
    g = sens.groupby(["category", "protection"]).size().reset_index(name="columns")
    st.plotly_chart(px.bar(g, x="category", y="columns", color="protection", barmode="stack",
                           color_discrete_map={"masked": "#2E9E6B", "tagged, not masked": "#F5A623", "no tag, no mask": "#D9534F"}), use_container_width=True)
    st.dataframe(sens[~sens["masked"]].drop(columns=["run_id", "run_ts"]).sort_values(["tagged", "category"]), use_container_width=True, hide_index=True)
