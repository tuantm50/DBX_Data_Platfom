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

st.subheader("What to focus on")
top = query(f"SELECT f.check_id, c.title, f.group_code, f.severity, f.weight, count(*) AS items FROM {t('audit_finding')} f "
            f"JOIN {t('audit_check_result')} c ON c.run_id = f.run_id AND c.check_id = f.check_id WHERE f.run_id = '{run_id}' "
            f"GROUP BY f.check_id, c.title, f.group_code, f.severity, f.weight")
if top.empty:
    st.success("No findings in this run.")
else:
    top["_o"] = top["severity"].map({"HIGH": 0, "MEDIUM": 1, "LOW": 2})
    top = top.sort_values(["_o", "weight", "items"], ascending=[True, False, False]).head(6).drop(columns="_o")
    st.dataframe(top.rename(columns={"check_id": "check", "group_code": "area"}), use_container_width=True, hide_index=True)
    st.caption("Highest severity and weight first. The full list with objects and reasons is on the Backlog page.")

hist = query(f"SELECT run_ts, overall_score FROM {t('audit_run')} ORDER BY run_ts")
if len(hist) > 1:
    import plotly.express as px
    st.subheader("Overall score by run")
    st.plotly_chart(px.line(hist, x="run_ts", y="overall_score", markers=True, range_y=[0, 5]), use_container_width=True)

st.subheader("All checks")
checks = query(f"SELECT check_id AS id, output, title, value, target, score, status, n_findings AS findings, note "
               f"FROM {t('audit_check_result')} WHERE run_id = '{run_id}' ORDER BY score ASC NULLS LAST")
st.dataframe(checks, use_container_width=True, hide_index=True)
st.caption("NOT_AVAILABLE = the source (for example a system table) is not readable in this workspace; INFO = shown but not scored. Both are left out of the score.")
