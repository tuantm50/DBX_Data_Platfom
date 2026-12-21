import pandas as pd
import streamlit as st

from db import header, query, score_color, t

run_id, prev_id = header("Scorecard")

groups = query(f"SELECT group_code, group_name, score FROM {t('audit_group_score')} WHERE run_id = '{run_id}'")
prev = {} if not prev_id else dict(query(f"SELECT group_code, score FROM {t('audit_group_score')} WHERE run_id = '{prev_id}'").values)
overall = query(f"SELECT overall_score FROM {t('audit_run')} WHERE run_id = '{run_id}'").iloc[0, 0]
prev_overall = None if not prev_id else query(f"SELECT overall_score FROM {t('audit_run')} WHERE run_id = '{prev_id}'").iloc[0, 0]

c1, c2 = st.columns([1, 3])
c1.metric("Overall score (0-5)", "n/a" if pd.isna(overall) else f"{overall:.2f}",
          None if prev_overall is None or pd.isna(overall) or pd.isna(prev_overall) else f"{overall - prev_overall:+.2f} vs previous run")
scored = groups.dropna(subset=["score"])
if not scored.empty:
    weak = scored.sort_values("score").iloc[0]
    c2.error(f"Weakest area: **{weak['group_name']}** ({weak['score']:.2f} / 5)")

st.subheader("Score by group (7 audit areas)")
cols = st.columns(4)
for i, r in enumerate(groups.itertuples()):
    delta = None if r.group_code not in prev or pd.isna(prev[r.group_code]) or pd.isna(r.score) else f"{r.score - prev[r.group_code]:+.2f}"
    with cols[i % 4]:
        with st.container(border=True):
            st.markdown(f"**{r.group_name}**")
            st.markdown(f"<span style='font-size:2rem;color:{score_color(r.score)}'>{'n/a' if pd.isna(r.score) else f'{r.score:.2f}'}</span> / 5", unsafe_allow_html=True)
            if delta: st.caption(f"{delta} vs previous run")

st.subheader("All checks")
checks = query(f"SELECT check_id AS id, output, title, value, target, score, status, n_findings AS findings, note "
               f"FROM {t('audit_check_result')} WHERE run_id = '{run_id}' ORDER BY score ASC NULLS LAST")
st.dataframe(checks, use_container_width=True, hide_index=True)
st.caption("NOT_AVAILABLE = the source (for example a system table) is not readable in this workspace; it is left out of the score.")
