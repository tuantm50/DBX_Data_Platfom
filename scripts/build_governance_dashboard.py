"""Generates dashboards/dbx_governance_admin.lvdash.json (run: py scripts/build_governance_dashboard.py)."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
E = "workspace.etl"
src_dash = json.loads((ROOT / "dashboards" / "dairy_sales_control_tower.lvdash.json").read_text(encoding="utf-8"))

def ds(name, display, sql):
    return {"name": name, "displayName": display, "queryLines": [sql]}

COMPONENTS = ["sensitive_tag_coverage", "owner_steward", "classified_tables", "write_safety", "dq_pass", "documentation"]
unpivot = ", ".join(f"'{c}', {c}" for c in COMPONENTS)
datasets = [
    ds("layer_score", "Layer score", f"SELECT * FROM {E}.gov_layer_score ORDER BY CASE layer WHEN 'BRZ' THEN 1 WHEN 'SIL' THEN 2 ELSE 3 END"),
    ds("components", "Score components by layer",
       f"SELECT layer, component, score FROM (SELECT layer, stack({len(COMPONENTS)}, {unpivot}) AS (component, score) FROM {E}.gov_layer_score) WHERE score IS NOT NULL"),
    ds("totals", "Platform totals",
       f"SELECT (SELECT round(avg(overall_score),1) FROM {E}.gov_layer_score) AS platform_score, "
       f"(SELECT count(DISTINCT src_path) FROM {E}.gov_source_summary) AS sources, "
       f"(SELECT count(DISTINCT src_type) FROM {E}.gov_source_summary) AS source_types, "
       f"(SELECT sum(n_tables) FROM {E}.gov_layer_score) AS tables, (SELECT sum(n_columns) FROM {E}.gov_layer_score) AS columns, "
       f"(SELECT sum(n_sensitive) FROM {E}.gov_layer_score) AS sensitive, "
       f"(SELECT sum(n_untagged_sensitive) FROM {E}.gov_layer_score) AS untagged, "
       f"(SELECT round(100.0*sum(CASE WHEN has_owner AND has_steward THEN 1 ELSE 0 END)/count(*),1) FROM {E}.gov_table_detail) AS owner_steward_pct, "
       f"(SELECT round(100.0*sum(CASE WHEN has_classification THEN 1 ELSE 0 END)/count(*),1) FROM {E}.gov_table_detail) AS classified_pct, "
       f"(SELECT count(*) FROM {E}.gov_write_access) AS write_violations"),
    ds("untagged", "Sensitive but untagged columns",
       f"SELECT layer, schema_name, table_name, column_name, detected_category FROM {E}.gov_column_detail WHERE status = 'UNTAGGED_SENSITIVE' ORDER BY layer, table_name, column_name"),
    ds("sens_by_cat", "Sensitive columns by category",
       f"SELECT layer, detected_category, CASE WHEN has_class_tag THEN 'Tagged' ELSE 'Untagged' END AS tag_state, count(*) AS n "
       f"FROM {E}.gov_column_detail WHERE detected_category IS NOT NULL GROUP BY ALL"),
    ds("tables", "Tables", f"SELECT layer, table_name, n_columns, n_sensitive, n_sensitive_tagged, table_owner, has_steward, has_classification FROM {E}.gov_table_detail ORDER BY layer, table_name"),
    ds("write_access", "Direct write access", f"SELECT layer, object, grantee, privilege FROM {E}.gov_write_access ORDER BY layer, object"),
    ds("sources", "Sources", f"SELECT src_type, src_path, job_name, tgt_table FROM {E}.gov_source_summary ORDER BY src_type, src_path"),
]
for L in ("BRZ", "SIL", "GLD"):
    datasets.append(ds(f"card_{L.lower()}", f"{L} score",
                       f"SELECT overall_score, rag, weakest_component, n_tables, n_columns, n_sensitive, n_untagged_sensitive FROM {E}.gov_layer_score WHERE layer = '{L}'"))

def q(dataset, fields, disaggregated=True, orders=None):
    return [{"name": "main_query", "query": {"datasetName": dataset, "fields": [{"name": n, "expression": x} for n, x in fields],
                                              "disaggregated": disaggregated, **({"orders": orders} if orders else {})}}]
def pos(x, y, w, h): return {"x": x, "y": y, "width": w, "height": h}
def text(name, md, p): return {"widget": {"name": name, "multilineTextboxSpec": {"lines": [md]}}, "position": p}
def counter(name, dataset, field, title, p, fmt="number"):
    return {"widget": {"name": name, "queries": q(dataset, [(field, f"`{field}`")]),
                       "spec": {"version": 2, "widgetType": "counter",
                                "encodings": {"value": {"fieldName": field, "displayName": title, "format": {"type": fmt, **({"decimalPlaces": {"type": "max", "places": 1}} if fmt != "number" else {})}}},
                                "frame": {"showTitle": True, "title": title}}}, "position": p}
def table(name, dataset, cols, title, p):
    return {"widget": {"name": name, "queries": q(dataset, [(c, f"`{c}`") for c, _ in cols]),
                       "spec": {"version": 2, "widgetType": "table", "encodings": {"columns": [{"fieldName": c, "displayName": d} for c, d in cols]},
                                "frame": {"showTitle": True, "title": title}}}, "position": p}
LAYER_COLOR = {"BRZ": "#B87333", "SIL": "#9AA5B1", "GLD": "#E6B422"}   # bronze, silver, gold
LAYER_ICON = {"BRZ": "🟫", "SIL": "⬜", "GLD": "🟨"}
TAG_COLOR = {"Tagged": "#2E9E6B", "Untagged": "#D9534F"}
def bar(name, dataset, x, yexpr, color, title, p, layout="group", cmap=None):
    fields = [(x, f"`{x}`"), (color, f"`{color}`"), ("y", yexpr)]
    return {"widget": {"name": name, "queries": q(dataset, fields, disaggregated=False),
                       "spec": {"version": 3, "widgetType": "bar", "mark": {"layout": layout},
                                "encodings": {"x": {"fieldName": x, "scale": {"type": "categorical"}},
                                              "y": {"fieldName": "y", "scale": {"type": "quantitative"}},
                                              "color": {"fieldName": color, "scale": {"type": "categorical", **({"mappings": [{"value": k, "color": v} for k, v in cmap.items()]} if cmap else {})}}},
                                "frame": {"showTitle": True, "title": title}}}, "position": p}

def page(name, display, layout): return {"name": name, "displayName": display, "pageType": "PAGE_TYPE_CANVAS", "layout": layout}

ov = [text("ov_title", "# DBX Data Governance Control Tower", pos(0, 0, 12, 1)),
      text("ov_sub", "Layer scorecards (BRZ → SIL → GLD). Score = weighted: sensitive-tag coverage 30, owner+steward 20, classified tables 15, write safety 15, DQ 10, documentation 10. Weakest component = the layer's weak point.", pos(0, 1, 12, 1))]
for i, L in enumerate(("brz", "sil", "gld")):
    ov.append(counter(f"score_{L}", f"card_{L}", "overall_score", f"{LAYER_ICON[L.upper()]} {L.upper()} overall score (0-100)", pos(i * 4, 2, 2, 3), "number"))
    ov.append(table(f"weak_{L}", f"card_{L}", [("rag", "RAG"), ("weakest_component", "Weak point"), ("n_untagged_sensitive", "Untagged sensitive")], f"{LAYER_ICON[L.upper()]} {L.upper()} status", pos(i * 4 + 2, 2, 2, 3)))
kp = [("sources", "Sources"), ("tables", "Tables"), ("columns", "Columns"), ("sensitive", "Sensitive columns"), ("untagged", "Sensitive, NOT tagged")]
for i, (f, t) in enumerate(kp):
    ov.append(counter(f"kpi_{f}", "totals", f, t, pos(i * 2 if i < 5 else 0, 5, 2, 2)))
ov.append(counter("kpi_platform", "totals", "platform_score", "Platform score", pos(10, 5, 2, 2)))
ov.append(counter("kpi_owner", "totals", "owner_steward_pct", "Tables with owner + steward (%)", pos(0, 7, 4, 2)))
ov.append(counter("kpi_class", "totals", "classified_pct", "Tables classified (%)", pos(4, 7, 4, 2)))
ov.append(counter("kpi_write", "totals", "write_violations", "Direct-write grants on prod", pos(8, 7, 4, 2)))
ov.append(bar("components_bar", "components", "component", "AVG(`score`)", "layer", "Score by component and layer (lowest bar = weak point)", pos(0, 9, 12, 6), cmap=LAYER_COLOR))

sens = [text("s_title", "## Sensitive data (PII / PHI / Confidential)", pos(0, 0, 12, 1)),
        bar("sens_cat", "sens_by_cat", "detected_category", "SUM(`n`)", "tag_state", "Sensitive columns by category: tagged vs untagged", pos(0, 1, 6, 6), "stack", cmap=TAG_COLOR),
        bar("sens_layer", "sens_by_cat", "layer", "SUM(`n`)", "tag_state", "Sensitive columns by layer: tagged vs untagged", pos(6, 1, 6, 6), "stack", cmap=TAG_COLOR),
        table("untagged_tbl", "untagged", [("layer", "Layer"), ("table_name", "Table"), ("column_name", "Column"), ("detected_category", "Detected as")],
              "Sensitive but NOT tagged (fix these first)", pos(0, 7, 12, 8))]
tb = [text("t_title", "## Tables, columns and ownership", pos(0, 0, 12, 1)),
      table("tables_tbl", "tables", [("layer", "Layer"), ("table_name", "Table"), ("n_columns", "Columns"), ("n_sensitive", "Sensitive"), ("n_sensitive_tagged", "Sensitive tagged"),
                                     ("table_owner", "Owner"), ("has_steward", "Steward"), ("has_classification", "Classified")], "All tables", pos(0, 1, 12, 10))]
ac = [text("a_title", "## Access and sources", pos(0, 0, 12, 1)),
      table("write_tbl", "write_access", [("layer", "Layer"), ("object", "Object"), ("grantee", "Grantee"), ("privilege", "Privilege")], "Principals with direct write on prod (allowlist excluded)", pos(0, 1, 12, 5)),
      table("src_tbl", "sources", [("src_type", "Type"), ("src_path", "Source object"), ("job_name", "Bronze job"), ("tgt_table", "Target table")], "Source systems feeding bronze", pos(0, 6, 12, 8))]

out = {"datasets": datasets,
       "pages": [page("overview", "Overview", ov), page("sensitive", "Sensitive data", sens), page("tables", "Tables & owners", tb), page("access", "Access & sources", ac)],
       "uiSettings": src_dash["uiSettings"]}
path = ROOT / "dashboards" / "dbx_governance_admin.lvdash.json"
path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", path, len(json.dumps(out)), "bytes")
