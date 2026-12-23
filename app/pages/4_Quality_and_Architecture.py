import plotly.express as px
import streamlit as st

from db import check_cards, header, query, t

run_id, _ = header("Quality & Architecture")
st.caption("DQ results come from the platform's own etl_dq_result table; the audit never runs rules on the data.")
check_cards(run_id, ["DQ01", "DQ02", "DQ03", "DQ04"], per_row=4, title="Data quality")
check_cards(run_id, ["AR01", "AR02", "AR03"], per_row=3, title="Architecture")

inv = query(f"SELECT * FROM {t('audit_inventory')} WHERE run_id = '{run_id}' AND in_scope AND table_type = 'TABLE' AND last_altered IS NOT NULL")
if not inv.empty:
    st.subheader("Data freshness: is each table updated within its expected cycle?")
    run_ts = query(f"SELECT run_ts FROM {t('audit_run')} WHERE run_id = '{run_id}'").iloc[0, 0]
    inv["age_hours"] = ((run_ts - inv["last_altered"]).dt.total_seconds() / 3600).round(1)
    limit = inv["fresh_limit_hours"] if "fresh_limit_hours" in inv.columns else None
    inv["limit_hours"] = 36 if limit is None else limit.fillna(36)
    inv["state"] = (inv["age_hours"] <= inv["limit_hours"]).map({True: "on time", False: "late"})
    g = inv.groupby(["layer", "state"]).size().reset_index(name="tables")
    a, b = st.columns([3, 2])
    a.plotly_chart(px.bar(g, x="tables", y="layer", color="state", orientation="h", barmode="stack", text="tables", height=260,
                          color_discrete_map={"on time": "#2E9E6B", "late": "#D9534F"}, category_orders={"layer": ["GLD", "SIL", "BRZ"]}),
                   use_container_width=True)
    lim = inv.groupby("layer")["limit_hours"].first()
    b.markdown("**Expected cycle** (metadata/audit_config.json)  \n" + "  \n".join(f"- {l}: updated within {int(h)} hours" for l, h in lim.items()))
    b.caption("A table is *late* when the hours since its last update are more than the expected cycle of its layer.")
    late = inv[inv["state"] == "late"].sort_values("age_hours", ascending=False)
    if late.empty:
        st.success("All tables were updated within their expected cycle.")
    else:
        late = late.assign(late_by_hours=(late["age_hours"] - late["limit_hours"]).round(1))
        st.dataframe(late[["layer", "table_name", "age_hours", "limit_hours", "late_by_hours"]]
                     .rename(columns={"age_hours": "hours since update", "limit_hours": "expected within (h)", "late_by_hours": "late by (h)"}).head(20),
                     use_container_width=True, hide_index=True)
