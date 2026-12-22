import plotly.express as px
import streamlit as st

from db import LAYER_ORDER, check_cards, header, query, t

run_id, _ = header("Metadata")
check_cards(run_id, ["MM01", "MM02", "MM03", "DG01", "DG03", "DG04", "DG02"])
st.caption("Lineage is only recorded for tracked jobs, so a table without it is reported as 'lineage not recorded yet', not as 'no lineage'. "
           "A NULL, empty or whitespace-only description counts as missing.")

inv = query(f"SELECT * FROM {t('audit_inventory')} WHERE run_id = '{run_id}' AND in_scope AND table_type = 'TABLE'")
if inv.empty:
    st.stop()
inv["owner_ok"] = inv["table_owner"].fillna("").str.strip() != ""
inv["both_ok"] = inv["owner_ok"] & inv["has_steward"]
g = inv.groupby("layer").agg(tables=("table_name", "count"), described=("has_comment", "mean"), owner=("owner_ok", "mean"), steward=("has_steward", "mean"),
                             both=("both_ok", "mean"), classified=("has_classification", "mean"), cols=("n_columns", "sum"), cols_desc=("n_described_columns", "sum")).reset_index()
g["columns_described"] = g["cols_desc"] / g["cols"].where(g["cols"] > 0)
m = g.melt(id_vars="layer", value_vars=["described", "columns_described", "owner", "steward", "both", "classified"])
m["value"] = m["value"] * 100
m["layer"] = m["layer"].astype("category").cat.set_categories([l for l in LAYER_ORDER if l in set(m["layer"])])
st.subheader("Coverage by layer (%)")
st.plotly_chart(px.bar(m.sort_values("layer"), x="variable", y="value", color="layer", barmode="group", labels={"value": "%", "variable": ""},
                       color_discrete_map={"BRZ": "#B87333", "SIL": "#9AA5B1", "GLD": "#E6B422"}), use_container_width=True)

st.subheader("Tables missing metadata (tables with sensitive columns first)")
miss = inv[(~inv["has_comment"]) | (~inv["owner_ok"]) | (~inv["has_steward"]) | (~inv["has_classification"])].copy()
miss["missing"] = miss.apply(lambda r: ", ".join(x for x, bad in (("description", not r["has_comment"]), ("owner", not r["owner_ok"]),
                                                                ("steward", not r["has_steward"]), ("classification", not r["has_classification"])) if bad), axis=1)
miss = miss.sort_values(["n_sensitive", "layer", "table_name"], ascending=[False, True, True])
st.dataframe(miss[["layer", "schema_name", "table_name", "n_sensitive", "missing"]], use_container_width=True, hide_index=True)
