import plotly.express as px
import streamlit as st

from db import LAYER_COLOR, LAYER_ORDER, check_cards, fmt_bytes, header, query, t

run_id, _ = header("Governance")
st.caption("What exists on the platform and how well sensitive data is labelled. Tagging lives on this page only; protection (masking) is on Security.")
inv = query(f"SELECT * FROM {t('audit_inventory')} WHERE run_id = '{run_id}'")
sens = query(f"SELECT * FROM {t('audit_sensitive_column')} WHERE run_id = '{run_id}'")
if "table_type" not in inv.columns:
    st.warning("This audit run predates the extended inventory. Run the dp_audit job again.")
    st.stop()
tbl, views = inv[inv["table_type"] == "TABLE"], inv[inv["table_type"] == "VIEW"]
tagged_n, sens_n = int(sens["tagged"].sum()), len(sens)
cat = sens.groupby("category").size().reindex(["PII", "PHI", "Confidential"], fill_value=0)

k = st.columns(4)
k[0].metric("Tables", len(tbl), f"{len(views)} views counted separately", delta_color="off")
k[1].metric("Columns", int(inv["n_columns"].sum()))
k[2].metric("Sensitive columns", sens_n, f"PII {cat['PII']} | PHI {cat['PHI']} | Confidential {cat['Confidential']}", delta_color="off")
scope = sens[sens["layer"] != "UNCLASSIFIED"]
k[3].metric("Sensitive, NOT tagged", sens_n - tagged_n, f"{int((~scope['tagged']).sum())} in brz/sil/gld (scored by DS01)", delta_color="off")
st.caption(f"{len(tbl)} tables in total, of which {int(tbl['in_scope'].sum())} are in the brz/sil/gld layers and scored by the checks. "
           f"The rest ({int((~tbl['in_scope']).sum())}) sit in other schemas (UNCLASSIFIED) and are inventory only.")
st.caption("Source of the sensitive label: **tag** = the customer tagged the column; **heuristic** = guessed from the column name "
           "(metadata/sensitivity_policy.csv), shown as 'suy doan'. A tag always wins over the guess.")

layer = inv.groupby("layer").agg(tables=("table_type", lambda s: int((s == "TABLE").sum())), columns=("n_columns", "sum")) \
           .reindex([l for l in LAYER_ORDER if l in set(inv["layer"])]).reset_index()
sl = sens.assign(status=sens["tagged"].map({True: "tagged", False: "untagged"})).groupby(["layer", "status"]).size().reset_index(name="columns")
a, b, c3 = st.columns(3)
a.plotly_chart(px.bar(layer, x="layer", y="tables", color="layer", color_discrete_map=LAYER_COLOR, title="Tables per layer"), use_container_width=True)
b.plotly_chart(px.bar(layer, x="layer", y="columns", color="layer", color_discrete_map=LAYER_COLOR, title="Columns per layer"), use_container_width=True)
if not sl.empty:
    c3.plotly_chart(px.bar(sl, x="layer", y="columns", color="status", barmode="stack", color_discrete_map={"tagged": "#2E9E6B", "untagged": "#D9534F"},
                           title="Sensitive columns per layer"), use_container_width=True)
if (layer["layer"] == "UNCLASSIFIED").any():
    st.caption("UNCLASSIFIED = tables whose schema does not match the layer convention in metadata/audit_config.json.")

check_cards(run_id, ["DS01", "DG02"], per_row=2, title="Tagging checks")

st.subheader("History (run vs run)")
hist = query(f"SELECT run_id, min(run_ts) AS run_ts, count_if(table_type = 'TABLE') AS tables, count_if(table_type = 'VIEW') AS views, "
             f"sum(n_columns) AS columns, sum(n_sensitive) AS sensitive, sum(n_sensitive - n_sensitive_tagged) AS sensitive_untagged "
             f"FROM {t('audit_inventory')} GROUP BY run_id ORDER BY run_ts")
if len(hist) > 1:
    st.plotly_chart(px.line(hist.melt(id_vars=["run_id", "run_ts"], value_vars=["tables", "sensitive", "sensitive_untagged"]), x="run_ts", y="value",
                            color="variable", markers=True), use_container_width=True)
else:
    st.info("Only one audit run so far. The trend appears after the next run.")

st.subheader("Tables and views")
a, b = st.columns(2)
ly = a.multiselect("Layer", sorted(inv["layer"].unique()), default=sorted(inv["layer"].unique()))
ty = b.multiselect("Type", ["TABLE", "VIEW"], default=["TABLE", "VIEW"])
v = inv[inv["layer"].isin(ly) & inv["table_type"].isin(ty)].copy()
v["size"] = v["size_bytes"].map(fmt_bytes)
st.dataframe(v[["layer", "schema_name", "table_name", "table_type", "n_columns", "n_sensitive", "n_sensitive_tagged", "table_owner", "size", "last_altered"]]
             .sort_values(["layer", "table_name"]), use_container_width=True, hide_index=True)
