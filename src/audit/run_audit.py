# Databricks notebook source
# Data audit run (phase 1: Databricks only). Reads METADATA only (information_schema, system tables, etl control tables),
# runs every enabled check in metadata/audit_checklist.csv with the conventions of metadata/audit_config.json, and appends
# the results, keyed by run_id, to:
#   etl.audit_run, audit_check_result, audit_group_score, audit_finding   scorecard, checks, backlog
#   etl.audit_inventory         one row per table/view (layer, type, columns, sensitive split, size, owner/steward/description)
#   etl.audit_sensitive_column  one row per sensitive column (category, source tag|heuristic, tagged, masked)
#   etl.audit_cost              list-price cost per day / owner / sku / tag set
# The Streamlit app reads these tables only. History of every run is kept so days can be compared.
import os
import sys
import json
import uuid
import datetime as dt
import pandas as pd
from pyspark.sql import functions as F

sys.path.append(os.path.abspath(".."))
from audit.connector import DatabricksConnector, UNCLASSIFIED, VIEW_TYPES
from audit.checks import CHECKS, load
from audit.scoring import GROUPS, SCORE_MAX, check_score, status, group_scores

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("WRITE_ALLOWLIST", "")
CAT = dbutils.widgets.get("CATALOG")
RUN_ID = uuid.uuid4().hex[:12]
RUN_TS = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)

cfg = json.load(open(os.path.abspath("../../metadata/audit_config.json"), encoding="utf-8"))
policy_pdf = pd.read_csv(os.path.abspath("../../metadata/sensitivity_policy.csv"), dtype=str)
policy = [(r.pattern, r.category, r.severity) for r in policy_pdf.itertuples()]
checklist = pd.read_csv(os.path.abspath("../../metadata/audit_checklist.csv"), dtype=str)
checklist = checklist[checklist.enabled == "1"]

me = spark.sql("SELECT current_user()").collect()[0][0]
now = spark.sql("SELECT current_timestamp() AS n").collect()[0][0].replace(tzinfo=None)
con = DatabricksConnector(spark, CAT, policy, cfg)
ctx = load(con, now)
ctx["allow"] = {me} | set(cfg["write_allowlist"]) | {x.strip() for x in dbutils.widgets.get("WRITE_ALLOWLIST").split(",") if x.strip()}

# COMMAND ----------

results, findings = [], []
for r in checklist.itertuples():
    fn = CHECKS.get(r.check_id)
    if fn is None:
        out = {"value": None, "findings": [], "note": "check not implemented"}
    else:
        try:
            out = fn(ctx)
        except Exception as e:
            out = {"value": None, "findings": [], "note": f"{type(e).__name__}: {str(e)[:120]}"}
    score = check_score(r.kind, float(r.target), out["value"])
    results.append(dict(run_id=RUN_ID, check_id=r.check_id, group_code=r.group_code, output=r.output, title=r.title, kind=r.kind,
                        value=None if out["value"] is None else float(round(out["value"], 2)), target=float(r.target),
                        weight=float(r.weight), severity=r.severity, score=score, status=status(score, r.kind, out["value"]),
                        n_findings=len(out["findings"]), note=out.get("note"), total=out.get("total"), unit=out.get("unit")))
    for obj, layer, reason in out["findings"]:
        findings.append((RUN_ID, r.check_id, r.group_code, r.severity, float(r.weight), obj, layer, reason))

gs = group_scores(results)
overall = [v for v in gs.values() if v is not None]
overall = round(sum(overall) / len(overall), 2) if overall else None


def save(rows, schema, name):
    spark.createDataFrame(rows, schema).withColumn("run_ts", F.lit(RUN_TS)) \
        .write.mode("append").option("mergeSchema", "true").saveAsTable(f"{CAT}.etl.{name}")


save([(RUN_ID, overall, len(results), sum(r["status"] == "NOT_AVAILABLE" for r in results), len(findings), me, int(SCORE_MAX))],
     "run_id string, overall_score double, n_checks int, n_not_available int, n_findings int, run_by string, score_max int", "audit_run")
save([(r["run_id"], r["check_id"], r["group_code"], r["output"], r["title"], r["kind"], r["value"], r["target"], r["weight"], r["severity"],
       r["score"], r["status"], r["n_findings"], r["note"], r["total"], r["unit"]) for r in results],
     "run_id string, check_id string, group_code string, output string, title string, kind string, value double, target double, "
     "weight double, severity string, score double, status string, n_findings int, note string, total int, unit string", "audit_check_result")
save([(RUN_ID, g, GROUPS[g], gs[g]) for g in GROUPS], "run_id string, group_code string, group_name string, score double", "audit_group_score")
save(findings, "run_id string, check_id string, group_code string, severity string, weight double, object string, layer string, reason string", "audit_finding")

# --- inventory: every non-system table and view, any schema (tables outside the layer convention = UNCLASSIFIED) -----
cols_by_tbl, desc_by_tbl = {}, {}
for c in ctx["columns_all"] or []:
    k = (c["schema_name"], c["table_name"])
    cols_by_tbl[k] = cols_by_tbl.get(k, 0) + 1
    desc_by_tbl[k] = desc_by_tbl.get(k, 0) + (1 if (c["comment"] or "").strip() else 0)
sens_by_tbl = {}
for s in ctx["sens"]:
    sens_by_tbl.setdefault((s["schema"], s["table"]), []).append(s)
sizes = ctx["sizes"] or {}
inv = []
for t in (ctx["tables_all"] or []):
    k = (t["schema_name"], t["table_name"])
    sl = sens_by_tbl.get(k, [])
    cat = lambda n: sum(1 for s in sl if s["category"] == n)
    inv.append((RUN_ID, con.layer(k[0]), k[0], k[1], "VIEW" if t["table_type"] in VIEW_TYPES else "TABLE", cols_by_tbl.get(k, 0), desc_by_tbl.get(k, 0),
                len(sl), cat("PII"), cat("PHI"), cat("Confidential"), sum(s["tagged"] for s in sl), sum(s["masked"] for s in sl),
                sum(s["source"] == "heuristic" for s in sl), t["table_owner"], "data_steward" in ctx["tbl_tagnames"].get(k, set()),
                "data_classification" in ctx["tbl_tagnames"].get(k, set()), bool((t["comment"] or "").strip()),
                sizes.get(k), t["last_altered"], k in ctx["tbl_set"], cfg["freshness_hours"].get(con.layer(k[0]))))
save(inv, "run_id string, layer string, schema_name string, table_name string, table_type string, n_columns int, n_described_columns int, "
          "n_sensitive int, n_pii int, n_phi int, n_confidential int, n_sensitive_tagged int, n_sensitive_masked int, n_sensitive_heuristic int, "
          "table_owner string, has_steward boolean, has_classification boolean, has_comment boolean, size_bytes long, last_altered timestamp, in_scope boolean, fresh_limit_hours int",
     "audit_inventory")
save([(RUN_ID, s["layer"], s["schema"], s["table"], s["column"], s["category"], s["source"], s["tagged"], s["masked"]) for s in ctx["sens"]],
     "run_id string, layer string, schema_name string, table_name string, column_name string, category string, source string, tagged boolean, masked boolean",
     "audit_sensitive_column")

# --- cost (aggregated per day / owner / sku / tag set; no query text, no data) --------------------------------------
cost_rows = [(RUN_ID, r["usage_date"], r["owner"], r["sku_name"], json.dumps(r["tags"], sort_keys=True) if r["tags"] else None, bool(r["tags"]),
              float(r["quantity"] or 0), float(r["cost_usd"] or 0)) for r in ctx["cost"] or []]
if cost_rows:
    save(cost_rows, "run_id string, usage_date date, owner string, sku_name string, tags string, has_tag boolean, quantity double, cost_usd double", "audit_cost")

print(f"run {RUN_ID}: overall {overall}, {len(results)} checks ({sum(r['status']=='NOT_AVAILABLE' for r in results)} not available), {len(findings)} findings")
display(spark.createDataFrame([(g, GROUPS[g], gs[g]) for g in GROUPS], "code string, group string, score double"))
display(spark.createDataFrame([(r["check_id"], r["title"], r["value"], r["score"], r["status"], r["note"]) for r in results],
                              "check string, title string, value double, score double, status string, note string"))
