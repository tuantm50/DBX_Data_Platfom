import pandas as pd
import plotly.express as px
import streamlit as st

from db import PASS_AT, SCORE_MAX, WARN_AT, factor, fmt_score, header, query, runs, score_color, t

run_id, prev_id = header("Overall")
k, kp = factor(run_id), (factor(prev_id) if prev_id else 1.0)

groups = query(f"SELECT group_code, group_name, score FROM {t('audit_group_score')} WHERE run_id = '{run_id}'")
groups["score"] = groups["score"] * k
prev = {} if not prev_id else {c: s * kp for c, s in query(f"SELECT group_code, score FROM {t('audit_group_score')} WHERE run_id = '{prev_id}'").values}
rr = runs()
overall = rr.loc[rr["run_id"] == run_id, "overall_score"].iloc[0] * k
prev_overall = None if not prev_id else rr.loc[rr["run_id"] == prev_id, "overall_score"].iloc[0] * kp

c1, c2 = st.columns([1, 3])
c1.metric(f"Overall score (0-{SCORE_MAX})", fmt_score(overall),
          None if prev_overall is None or pd.isna(overall) or pd.isna(prev_overall) else f"{overall - prev_overall:+.1f} vs previous run")
scored = groups.dropna(subset=["score"])
if not scored.empty:
    weak = scored.sort_values("score").iloc[0]
    c2.error(f"Weakest area: **{weak['group_name']}** ({weak['score']:.1f} / {SCORE_MAX})")

with st.expander("How the score is calculated", expanded=True):
    a, b, c = st.columns(3)
    a.markdown("**1. Each check** is measured on the metadata (for example the % of tables with an owner) and turned into a score from 0 to "
               f"{SCORE_MAX}. A percentage check scores `10 x value / target`; a count check scores 10 at zero and falls to 0 at its limit. "
               "The rule of every check is shown at the bottom of its page.")
    b.markdown("**2. Each area** (the 7 cards below) is the weighted average of its checks. The weight shows how much a check matters "
               "(for example sensitive columns without a tag weigh 4, table descriptions weigh 2). Checks that cannot be read "
               "(`NOT_AVAILABLE`) or are information only (`INFO`) are left out.")
    c.markdown("**3. The overall score** is the plain average of the 7 area scores.  \n"
               f"<span style='color:#2E9E6B'>green</span> {PASS_AT:g} to {SCORE_MAX} = PASS &nbsp; "
               f"<span style='color:#F5A623'>amber</span> {WARN_AT:g} to {PASS_AT:g} = WARN &nbsp; "
               f"<span style='color:#D9534F'>red</span> below {WARN_AT:g} = FAIL", unsafe_allow_html=True)

st.subheader(f"Score by area (click a card to open its page, 0-{SCORE_MAX})")
# area -> page that shows its checks
PAGE = {"GOV": "pages/1_Governance.py", "SEC": "pages/2_Security.py", "META": "pages/3_Metadata.py", "DQ": "pages/4_Quality_and_Architecture.py",
        "ARCH": "pages/4_Quality_and_Architecture.py", "OPS": "pages/5_Cost_and_Storage.py", "INT": "pages/5_Cost_and_Storage.py"}
cols = st.columns(4)
for i, r in enumerate(groups.itertuples()):
    delta = None if r.group_code not in prev or pd.isna(prev[r.group_code]) or pd.isna(r.score) else f"{r.score - prev[r.group_code]:+.1f}"
    with cols[i % 4]:
        with st.container(border=True, height=150):
            st.page_link(PAGE[r.group_code], label=f"**{r.group_name}**  ->", use_container_width=True)
            st.markdown(f"<span style='font-size:2rem;color:{score_color(r.score)}'>{fmt_score(r.score)}</span> / {SCORE_MAX}", unsafe_allow_html=True)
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
    st.page_link("pages/6_Backlog.py", label="Full list with objects and reasons: Backlog ->")

hist = rr.sort_values("run_ts").assign(score=lambda d: d["overall_score"] * (SCORE_MAX / d["score_max"]))
st.subheader("Score trend by run")
if len(hist) > 1:
    gh = query(f"SELECT run_id, group_name AS series, score FROM {t('audit_group_score')}")
    scale = rr.set_index("run_id").apply(lambda r: SCORE_MAX / r["score_max"], axis=1)       # older runs were stored on 0-5
    gh = gh[gh["run_id"].isin(scale.index)].assign(run_ts=lambda d: d["run_id"].map(rr.set_index("run_id")["run_ts"]),
                                                   score=lambda d: d["score"] * d["run_id"].map(scale))
    long = pd.concat([hist.assign(series="Overall")[["run_ts", "series", "score"]], gh[["run_ts", "series", "score"]]], ignore_index=True)
    fig = px.line(long.sort_values("run_ts"), x="run_ts", y="score", color="series", markers=True, range_y=[0, SCORE_MAX])
    fig.for_each_trace(lambda tr: tr.update(line=dict(width=5, color="#111111"), marker=dict(size=9)) if tr.name == "Overall" else tr.update(line=dict(width=2)))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("The thick black line is the overall score (the average of the area scores). The thinner lines are the 7 areas, so you can see "
               "which area moved the overall score between two runs. Click a name in the legend to hide or show a line. Each point is one audit run.")
else:
    st.info("Only one audit run so far. The trend appears after the next run of dp_audit.")

st.subheader("All checks")
checks = query(f"SELECT check_id AS id, output, title, value, target, score, status, n_findings AS findings, note "
               f"FROM {t('audit_check_result')} WHERE run_id = '{run_id}' ORDER BY score ASC NULLS LAST")
checks["score"] = (checks["score"] * k).round(1)
st.dataframe(checks, use_container_width=True, hide_index=True)
st.caption("NOT_AVAILABLE = the source (for example a system table) is not readable in this workspace; INFO = shown but not scored. Both are left out of the score.")
