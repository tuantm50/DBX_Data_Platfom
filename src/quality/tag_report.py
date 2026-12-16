# Databricks notebook source
# Tag report for a catalog: lists EVERY tag (table and column level), the sensitive-data coverage, and the columns that
# still need a tag. Port of FRT_Sensitive_Tagging_PROD.ipynb (same classification rules and overview figures), but it
# writes Delta tables instead of an Excel file, so it can be scheduled and shown in SQL / dashboards.
#   <CATALOG>.etl.tag_inventory       one row per tag (table or column), all tags in the catalog
#   <CATALOG>.etl.tag_report_summary  overview metrics (the Overview sheet of the PROD notebook)
#   <CATALOG>.etl.tag_report_detail   every column of a table that has at least one sensitive column
# Read-only on the data. Only the three tables above are written (overwritten each run = latest snapshot).
# Auto scan results (system.data_classification) are used when available; on Free Edition they are not, so the
# report then covers manual tags only and says so in the summary.
import collections
import datetime as dt
from pyspark.sql import functions as F

dbutils.widgets.text("CATALOG", "workspace")
CAT = dbutils.widgets.get("CATALOG")
CATQ = f"{CAT}.information_schema"
EXCLUDE_SCHEMAS = ["information_schema"]
EX = ", ".join(f"'{x}'" for x in EXCLUDE_SCHEMAS)
TABLE_TYPES = ("MANAGED", "STREAMING_TABLE", "MANAGED_SHALLOW_CLONE", "EXTERNAL")   # not VIEW / METRIC_VIEW
RUN_TS = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)

# --- classification rules (from the PROD notebook) ------------------------------------------------------------------
def system_tag(n): return n.startswith("class.") or n.startswith("system.")
def is_pii(n, v): return n in ("pii", "pii_type", "pii_direct") or (n == "sensitivity_group" and v == "pii")
def is_phi(n, v): return n == "phi" or (n == "sensitivity_group" and v == "phi")
def is_conf(n, v): return n.lower() == "confidential" or (n == "data_classification" and (v or "").lower() == "confidential")
def is_sensitive(lb): return any(is_pii(n, v) or is_phi(n, v) or is_conf(n, v) for n, v in lb)

def q(sql):
    return [tuple(r) for r in spark.sql(sql).collect()]

warnings = []
tables = q(f"SELECT table_schema, table_name, table_type FROM {CATQ}.tables WHERE table_schema NOT IN ({EX})")
columns = q(f"SELECT table_schema, table_name, column_name, full_data_type FROM {CATQ}.columns "
            f"WHERE table_schema NOT IN ({EX}) ORDER BY table_schema, table_name, ordinal_position")
col_tags = q(f"SELECT schema_name, table_name, column_name, tag_name, tag_value FROM {CATQ}.column_tags WHERE schema_name NOT IN ({EX})")
tbl_tags = q(f"SELECT schema_name, table_name, tag_name, tag_value FROM {CATQ}.table_tags WHERE schema_name NOT IN ({EX})")
try:
    scan = q(f"SELECT schema_name, table_name, column_name, class_tag, class_tag_value FROM system.data_classification.results "
             f"WHERE catalog_name = '{CAT}' AND exclusion_state IS NULL")
except Exception as e:
    scan = []
    warnings.append(f"Auto scan results not available ({type(e).__name__}); report covers manual tags only")

# COMMAND ----------

tbl = {(s, t) for s, t, typ in tables if typ in TABLE_TYPES}
cols = [(s, t, c, typ) for s, t, c, typ in columns if (s, t) in tbl]
tagged, scanned = collections.defaultdict(set), collections.defaultdict(set)
for s, t, c, n, v in col_tags:
    if not system_tag(n): tagged[(s, t, c)].add((n, v or ""))
for s, t, c, n, v in scan:
    if n and not system_tag(n): scanned[(s, t, c)].add((n, v or ""))
scanned_cols = {(s, t, c) for s, t, c, *_ in scan}

# inventory: every tag in the catalog, table and column level
inv = [("TABLE", s, t, None, n, v or "") for s, t, n, v in tbl_tags]
inv += [("COLUMN", s, t, c, n, v or "") for s, t, c, n, v in col_tags]

# detail: every column of tables that have at least one sensitive column
detail, per_table = [], collections.defaultdict(list)
for s, t, c, typ in cols:
    k = (s, t, c)
    lb = tagged.get(k, set()) | scanned.get(k, set())
    if not is_sensitive(lb): continue
    tg = tagged.get(k, set())
    row = dict(schema=s, table=t, column=c, type=typ,
               pii=any(is_pii(n, v) for n, v in lb), phi=any(is_phi(n, v) for n, v in lb),
               conf=any(is_conf(n, v) for n, v in lb), tagged=is_sensitive(tg),
               tags="; ".join(sorted(f"{n} = {v}" if v else n for n, v in tg)) or None,
               scan="; ".join(sorted(f"{n}:{v}" if v else n for n, v in scanned.get(k, set()))) or None)
    detail.append(row); per_table[(s, t)].append(row)
# tables that still miss a tag first, then the rest, columns keep their table order
detail = [r for tb in sorted(per_table, key=lambda x: (all(r["tagged"] for r in per_table[x]), x)) for r in per_table[tb]]

# summary (same figures as the Overview sheet of the PROD notebook)
n_cols = len(cols)
n_sens = len(detail)
n_tag_sens = sum(r["tagged"] for r in detail)
tagged_any = sum(1 for s, t, c, _ in cols if any(not system_tag(n) for n, _ in tagged.get((s, t, c), ())))
pct = lambda a, b: round(a / b, 4) if b else None
summary = [
    ("Tables (no views)", len(tbl), None),
    ("Columns in those tables", n_cols, None),
    ("Columns with any manual tag", tagged_any, pct(tagged_any, n_cols)),
    ("Columns covered by auto scan", sum((s, t, c) in scanned_cols for s, t, c, _ in cols), pct(sum((s, t, c) in scanned_cols for s, t, c, _ in cols), n_cols)),
    ("Sensitive columns (PII, PHI, Confidential)", n_sens, pct(n_sens, n_cols)),
    ("   of which PII", sum(r["pii"] for r in detail), None),
    ("   of which PHI", sum(r["phi"] for r in detail), None),
    ("   of which Confidential", sum(r["conf"] for r in detail), None),
    ("Sensitive columns WITH a tag", n_tag_sens, pct(n_tag_sens, n_sens)),
    ("Sensitive columns WITHOUT a tag", n_sens - n_tag_sens, pct(n_sens - n_tag_sens, n_sens)),
    ("Table-level tags", sum(1 for x in inv if x[0] == "TABLE"), None),
    ("Column-level tags", sum(1 for x in inv if x[0] == "COLUMN"), None),
]

# COMMAND ----------

inv_schema = "object_type string, schema_name string, table_name string, column_name string, tag_name string, tag_value string"
det_schema = ("schema_name string, table_name string, column_name string, table_type string, pii boolean, phi boolean, "
              "confidential boolean, tagged boolean, tags string, auto_scan string")
sum_schema = "metric string, value long, pct double"

spark.createDataFrame(inv, inv_schema).withColumn("run_ts", F.lit(RUN_TS)) \
    .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{CAT}.etl.tag_inventory")
spark.createDataFrame([(r["schema"], r["table"], r["column"], r["type"], r["pii"], r["phi"], r["conf"], r["tagged"], r["tags"], r["scan"]) for r in detail],
                      det_schema).withColumn("run_ts", F.lit(RUN_TS)) \
    .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{CAT}.etl.tag_report_detail")
sum_rows = [(m, v, p) for m, v, p in summary] + [(f"Warning: {w}", None, None) for w in warnings]
spark.createDataFrame(sum_rows, sum_schema).withColumn("run_ts", F.lit(RUN_TS)) \
    .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{CAT}.etl.tag_report_summary")

print(f"{len(inv)} tags, {n_sens} sensitive columns, {n_tag_sens} tagged. Tables: {CAT}.etl.tag_inventory, tag_report_detail, tag_report_summary")
for w in warnings: print("Warning:", w)
display(spark.table(f"{CAT}.etl.tag_report_summary"))
