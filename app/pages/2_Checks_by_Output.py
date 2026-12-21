import plotly.express as px
import streamlit as st

from db import header, query, score_color, t

run_id, _ = header("Checks by output")
res = query(f"SELECT * FROM {t('audit_check_result')} WHERE run_id = '{run_id}'")
fnd = query(f"SELECT check_id, object, layer, reason FROM {t('audit_finding')} WHERE run_id = '{run_id}'")

for out in ["Governance", "Security", "Metadata", "Quality", "Operations", "Integration", "Architecture"]:
    sub = res[res["output"] == out].sort_values("check_id")
    if sub.empty:
        continue
    st.subheader(out)
    cols = st.columns(max(1, len(sub)))
    for col, r in zip(cols, sub.itertuples()):
        with col, st.container(border=True):
            st.caption(f"{r.check_id}  {r.title}")
            val = "n/a" if r.value != r.value else (f"{r.value:.1f}%" if r.kind == "pct" else f"{r.value:.0f}")
            st.markdown(f"<span style='font-size:1.8rem;color:{score_color(r.score)}'>{val}</span>", unsafe_allow_html=True)
            st.caption(f"score {'n/a' if r.score != r.score else f'{r.score:.1f}'} / 5  |  {r.status}")
            if r.note: st.caption(f"Note: {r.note}")
    with st.expander(f"Findings for {out}"):
        ids = set(sub["check_id"])
        st.dataframe(fnd[fnd["check_id"].isin(ids)], use_container_width=True, hide_index=True)
