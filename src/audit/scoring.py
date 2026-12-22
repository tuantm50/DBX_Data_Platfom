"""Metric -> 0-5 score per check, weighted average per group, overall = mean of group scores."""

GROUPS = {"GOV": "Data Governance", "SEC": "Data Security", "META": "Metadata Management", "DQ": "Data Quality",
          "OPS": "Storage and Operations", "INT": "Integration and Interoperability", "ARCH": "Architecture, Modeling and Design"}


def check_score(kind, target, value):
    """pct: higher is better, `target` pct = full marks. count: 0 = full marks, `target` or more = 0. info: shown, never scored."""
    if value is None or kind == "info":
        return None
    if kind == "pct":
        return round(min(5.0, 5.0 * value / target), 2)
    return round(max(0.0, 5.0 * (1 - value / target)), 2)


def status(score, kind="pct", value=None):
    if kind == "info":
        return "INFO" if value is not None else "NOT_AVAILABLE"
    if score is None: return "NOT_AVAILABLE"
    return "PASS" if score >= 4 else "WARN" if score >= 2.5 else "FAIL"


def group_scores(results):
    """results: dicts with group_code, weight, score. NOT_AVAILABLE and INFO checks are left out of the weighted average."""
    out = {}
    for g in GROUPS:
        rs = [r for r in results if r["group_code"] == g and r["score"] is not None]
        w = sum(r["weight"] for r in rs)
        out[g] = round(sum(r["weight"] * r["score"] for r in rs) / w, 2) if w else None
    return out
