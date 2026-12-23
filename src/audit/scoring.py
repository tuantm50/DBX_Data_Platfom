"""Metric -> 0-10 score per check, weighted average per group, overall = mean of group scores."""

SCORE_MAX = 10.0
PASS_AT, WARN_AT = 8.0, 5.0   # PASS >= 8, WARN >= 5, FAIL below

GROUPS = {"GOV": "Data Governance", "SEC": "Data Security", "META": "Metadata Management", "DQ": "Data Quality",
          "OPS": "Storage and Operations", "INT": "Integration and Interoperability", "ARCH": "Architecture, Modeling and Design"}


def check_score(kind, target, value):
    """pct: higher is better, `target` pct = full marks. count: 0 = full marks, `target` or more = 0. info: shown, never scored."""
    if value is None or kind == "info":
        return None
    if kind == "pct":
        return round(min(SCORE_MAX, SCORE_MAX * value / target), 2)
    return round(max(0.0, SCORE_MAX * (1 - value / target)), 2)


def status(score, kind="pct", value=None):
    if kind == "info":
        return "INFO" if value is not None else "NOT_AVAILABLE"
    if score is None: return "NOT_AVAILABLE"
    return "PASS" if score >= PASS_AT else "WARN" if score >= WARN_AT else "FAIL"


def group_scores(results):
    """results: dicts with group_code, weight, score. NOT_AVAILABLE and INFO checks are left out of the weighted average."""
    out = {}
    for g in GROUPS:
        rs = [r for r in results if r["group_code"] == g and r["score"] is not None]
        w = sum(r["weight"] for r in rs)
        out[g] = round(sum(r["weight"] * r["score"] for r in rs) / w, 2) if w else None
    return out
