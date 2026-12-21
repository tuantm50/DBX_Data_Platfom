import plotly.express as px
import streamlit as st

from db import LAYER_COLOR, header, query, t

run_id, _ = header("Inventory")
inv = query(f"SELECT * FROM {t('audit_inventory')} WHERE run_id = '{run_id}'")
layer = inv.groupby("layer").agg(tables=("table_name", "count"), columns=("n_columns", "sum"), sensitive=("n_sensitive", "sum"),
                                 tagged=("n_sensitive_tagged", "sum")).reset_index()
layer["untagged"] = layer["sensitive"] - layer["tagged"]

k = st.columns(4)
k[0].metric("Tables", int(layer["tables"].sum()))
k[1].metric("Columns", int(layer["columns"].sum()))
k[2].metric("Sensitive columns (heuristic)", int(layer["sensitive"].sum()))
k[3].metric("Sensitive, NOT tagged", int(layer["untagged"].sum()))

a, b = st.columns(2)
a.plotly_chart(px.bar(layer, x="layer", y="tables", color="layer", color_discrete_map=LAYER_COLOR, title="Tables per layer"), use_container_width=True)
b.plotly_chart(px.bar(layer.melt(id_vars="layer", value_vars=["tagged", "untagged"]), x="layer", y="value", color="variable", barmode="stack",
                      color_discrete_map={"tagged": "#2E9E6B", "untagged": "#D9534F"}, title="Sensitive columns: tagged vs untagged"), use_container_width=True)

st.subheader("Tables")
sel = st.multiselect("Layer", sorted(inv["layer"].unique()), default=sorted(inv["layer"].unique()))
st.dataframe(inv[inv["layer"].isin(sel)].drop(columns=["run_id", "schema_name", "run_ts"]).sort_values(["layer", "table_name"]), use_container_width=True, hide_index=True)
st.caption("Sensitive columns are detected by column-name rules (metadata/sensitivity_policy.csv); this is a heuristic, not a data scan.")
