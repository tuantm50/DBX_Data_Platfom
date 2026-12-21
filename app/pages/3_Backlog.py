import streamlit as st

from db import header, query, t

run_id, _ = header("Backlog (findings to fix)")
f = query(f"SELECT f.check_id, c.title, f.group_code, f.severity, f.weight, f.object, f.layer, f.reason "
          f"FROM {t('audit_finding')} f JOIN {t('audit_check_result')} c ON c.run_id = f.run_id AND c.check_id = f.check_id WHERE f.run_id = '{run_id}'")
order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
f["_o"] = f["severity"].map(order)
f = f.sort_values(["_o", "weight"], ascending=[True, False]).drop(columns="_o")

a, b, c = st.columns(3)
sev = a.multiselect("Severity", list(order), default=list(order))
grp = b.multiselect("Group", sorted(f["group_code"].unique()), default=sorted(f["group_code"].unique()))
lay = c.multiselect("Layer", sorted(f["layer"].unique()), default=sorted(f["layer"].unique()))
view = f[f["severity"].isin(sev) & f["group_code"].isin(grp) & f["layer"].isin(lay)]
st.metric("Findings", len(view))
st.dataframe(view, use_container_width=True, hide_index=True)
st.download_button("Download CSV", view.to_csv(index=False).encode("utf-8"), "audit_backlog.csv", "text/csv")
