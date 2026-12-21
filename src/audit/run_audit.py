# Databricks notebook source
# Data audit run (phase 1: Databricks only). Reads METADATA only (information_schema, system tables, etl control tables),
# runs every enabled check in metadata/audit_checklist.csv, and appends the results, keyed by run_id, to:
#   etl.audit_run, etl.audit_check_result, etl.audit_group_score, etl.audit_finding, etl.audit_inventory
# The Streamlit app reads these tables only.
import os
import sys
import uuid
import datetime as dt
import pandas as pd
from pyspark.sql import functions as F

sys.path.append(os.path.abspath(".."))
from audit.connector import DatabricksConnector, LAYERS
from audit.checks import CHECKS, load
from audit.scoring import GROUPS, check_score, status, group_scores

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("WRITE_ALLOWLIST", "")
CAT = dbutils.widgets.get("CATALOG")
RUN_ID = uuid.uuid4().hex[:12]
RUN_TS = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)

policy_pdf = pd.read_csv(os.path.abspath("../../metadata/sensitivity_policy.csv"), dtype=str)
policy = [(r.pattern, r.category, r.severity) for r in policy_pdf.itertuples()]
checklist = pd.read_csv(os.path.abspath("../../metadata/audit_checklist.csv"), dtype=str)
checklist = checklist[checklist.enabled == "1"]

me = spark.sql("SELECT current_user()").collect()[0][0]
con = DatabricksConnector(spark, CAT, policy)
ctx = load(con)
ctx["allow"] = {me} | {x.strip() for x in dbutils.widgets.get("WRITE_ALLOWLIST").split(",") if x.strip()}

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
                        weight=float(r.weight), severity=r.severity, score=score, status=status(score),
                        n_findings=len(out["findings"]), note=out.get("note")))
    for obj, layer, reason in out["findings"]:
        findings.append((RUN_ID, r.check_id, r.group_code, r.severity, float(r.weight), obj, layer, reason))

gs = group_scores(results)
overall = [v for v in gs.values() if v is not None]
overall = round(sum(overall) / len(overall), 2) if overall else None

def save(rows, schema, name):
    spark.createDataFrame(rows, schema).withColumn("run_ts", F.lit(RUN_TS)) \
        .write.mode("append").option("mergeSchema", "true").saveAsTable(f"{CAT}.etl.{name}")

save([(RUN_ID, overall, len(results), sum(r["status"] == "NOT_AVAILABLE" for r in results), len(findings), me)],
     "run_id string, overall_score double, n_checks int, n_not_available int, n_findings int, run_by string", "audit_run")
save([(r["run_id"], r["check_id"], r["group_code"], r["output"], r["title"], r["kind"], r["value"], r["target"], r["weight"], r["severity"],
       r["score"], r["status"], r["n_findings"], r["note"]) for r in results],
     "run_id string, check_id string, group_code string, output string, title string, kind string, value double, target double, "
     "weight double, severity string, score double, status string, n_findings int, note string", "audit_check_result")
save([(RUN_ID, g, GROUPS[g], gs[g]) for g in GROUPS], "run_id string, group_code string, group_name string, score double", "audit_group_score")
save(findings, "run_id string, check_id string, group_code string, severity string, weight double, object string, layer string, reason string", "audit_finding")

inv = []
cols_by_tbl = {}
for c in ctx["columns"] or []:
    cols_by_tbl.setdefault((c["schema_name"], c["table_name"]), []).append(c["column_name"])
sens_by_tbl = {}
for s, t, c, cat in ctx["sens_cols"]:
    sens_by_tbl.setdefault((s, t), []).append(c)
for t in ctx["tables"] or []:
    k = (t["schema_name"], t["table_name"])
    sens = sens_by_tbl.get(k, [])
    inv.append((RUN_ID, LAYERS[k[0]], k[0], k[1], len(cols_by_tbl.get(k, [])), len(sens),
                sum(1 for c in sens if (k[0], k[1], c) in ctx["col_class"]), t["table_owner"],
                "data_steward" in ctx["tbl_tagnames"].get(k, set()), "data_classification" in ctx["tbl_tagnames"].get(k, set()),
                bool((t["comment"] or "").strip())))
save(inv, "run_id string, layer string, schema_name string, table_name string, n_columns int, n_sensitive int, n_sensitive_tagged int, "
          "table_owner string, has_steward boolean, has_classification boolean, has_comment boolean", "audit_inventory")

print(f"run {RUN_ID}: overall {overall}, {len(results)} checks ({sum(r['status']=='NOT_AVAILABLE' for r in results)} not available), {len(findings)} findings")
display(spark.createDataFrame([(g, GROUPS[g], gs[g]) for g in GROUPS], "code string, group string, score double"))
display(spark.createDataFrame([(r["check_id"], r["title"], r["value"], r["score"], r["status"], r["note"]) for r in results],
                              "check string, title string, value double, score double, status string, note string"))
