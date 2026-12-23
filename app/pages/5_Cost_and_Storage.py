import plotly.express as px
import streamlit as st

from db import LAYER_COLOR, check_cards, fmt_bytes, header, query, t

run_id, _ = header("Cost & Storage")
st.caption("List-price cost from system.billing (aggregated per day, owner, SKU and tag set). Queries and data are never read. "
           "This page also holds the operations and integration checks (jobs and batches).")
check_cards(run_id, ["OP05", "OP06", "OP02", "OP04"], per_row=4, title="Cost and storage")
check_cards(run_id, ["OP03", "OP01", "IN01", "IN02"], per_row=4, title="Jobs and pipelines")

inv = query(f"SELECT layer, table_name, size_bytes FROM {t('audit_inventory')} WHERE run_id = '{run_id}' AND table_type = 'TABLE' AND size_bytes IS NOT NULL")
if not inv.empty:
    st.subheader("Storage by layer")
    s = inv.groupby("layer")["size_bytes"].sum().reset_index()
    s["GB"] = s["size_bytes"] / 1024 ** 3
    a, b = st.columns(2)
    a.plotly_chart(px.bar(s, x="layer", y="GB", color="layer", color_discrete_map=LAYER_COLOR), use_container_width=True)
    top = inv.sort_values("size_bytes", ascending=False).head(10).assign(size=lambda d: d["size_bytes"].map(fmt_bytes))
    b.caption("Largest tables"); b.dataframe(top[["layer", "table_name", "size"]], use_container_width=True, hide_index=True)

try:
    cost = query(f"SELECT * FROM {t('audit_cost')} WHERE run_id = '{run_id}'")
except Exception:
    cost = None
if cost is None or cost.empty:
    st.info("No billing data in this run (system.billing is not readable or empty in this workspace).")
    st.stop()
st.subheader("Cost over the audit window")
st.metric("Total list-price cost (USD)", f"{cost['cost_usd'].sum():,.2f}")
a, b = st.columns(2)
own = cost.groupby("owner")["cost_usd"].sum().reset_index().sort_values("cost_usd", ascending=False).head(15)
a.plotly_chart(px.bar(own, x="cost_usd", y="owner", orientation="h", title="Cost by owner / machine account"), use_container_width=True)
tg = cost.assign(tagged=cost["has_tag"].map({True: "tagged", False: "untagged"})).groupby("tagged")["cost_usd"].sum().reset_index()
b.plotly_chart(px.pie(tg, names="tagged", values="cost_usd", title="Cost with / without a tag", color="tagged", color_discrete_map={"tagged": "#2E9E6B", "untagged": "#D9534F"}), use_container_width=True)
day = cost.groupby("usage_date")["cost_usd"].sum().reset_index()
st.plotly_chart(px.line(day, x="usage_date", y="cost_usd", markers=True, title="Daily cost"), use_container_width=True)
sku = cost.groupby("sku_name")["cost_usd"].sum().reset_index().sort_values("cost_usd", ascending=False).head(10)
st.dataframe(sku, use_container_width=True, hide_index=True)
