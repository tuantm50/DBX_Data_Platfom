# Databricks notebook source
# Governance scorecard for the admin dashboard (brz -> sil -> gld). Read-only on data; overwrites these tables:
#   etl.sensitivity_policy   name patterns that mark a column as expected-sensitive (from metadata/sensitivity_policy.csv)
#   etl.gov_column_detail    every column: detected sensitivity vs. actual tags -> TAGGED / UNTAGGED_SENSITIVE / NOT_SENSITIVE
#   etl.gov_table_detail     every table: columns, sensitive, owner, steward, classification
#   etl.gov_write_access     principals with direct write (MODIFY / ALL PRIVILEGES) on layer schemas/tables
#   etl.gov_source_summary   source objects from etl.etl_job
#   etl.gov_layer_score      one row per layer, component scores 0-100, overall score, weakest component, RAG
# Free Edition has no auto classification: "sensitive" = column-name policy (heuristic); "protected" = a UC tag exists.
import os
import re
import datetime as dt
import pandas as pd
from pyspark.sql import functions as F

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("WRITE_ALLOWLIST", "")   # comma list of principals allowed to write (job run-as is added automatically)
CAT = dbutils.widgets.get("CATALOG")
IS = f"{CAT}.information_schema"
LAYERS = {"brz": "BRZ", "sil": "SIL", "gld": "GLD"}
RUN_TS = dt.datetime.now(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)
CLASS_TAGS = {"pii", "pii_type", "pii_direct", "phi", "confidential", "sensitivity", "sensitivity_group", "data_classification"}
WEIGHTS = {"sensitive_tag_coverage": 30, "owner_steward": 20, "classified_tables": 15, "write_safety": 15, "dq_pass": 10, "documentation": 10}

def q(sql): return [tuple(r) for r in spark.sql(sql).collect()]
def save(rows, schema, name):
    spark.createDataFrame(rows, schema).withColumn("run_ts", F.lit(RUN_TS)) \
        .write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{CAT}.etl.{name}")

me = spark.sql("SELECT current_user()").collect()[0][0]
allow = {me} | {x.strip() for x in dbutils.widgets.get("WRITE_ALLOWLIST").split(",") if x.strip()}

# --- policy ---------------------------------------------------------------------------------------------------------
pol = pd.read_csv(os.path.abspath("../../metadata/sensitivity_policy.csv"), dtype=str)
policy = [(r.pattern, r.category, r.severity) for r in pol.itertuples()]
save(policy, "pattern string, category string, severity string", "sensitivity_policy")
def detect(col):
    for p, cat, _ in policy:
        if re.search(p, col.lower()): return cat
    return None

# --- read catalog ---------------------------------------------------------------------------------------------------
ls = ", ".join(f"'{s}'" for s in LAYERS)
tables = q(f"SELECT table_schema, table_name, table_owner, comment FROM {IS}.tables WHERE table_schema IN ({ls}) "
           f"AND table_type IN ('MANAGED','STREAMING_TABLE','MANAGED_SHALLOW_CLONE','EXTERNAL')")
columns = q(f"SELECT table_schema, table_name, column_name, comment FROM {IS}.columns WHERE table_schema IN ({ls})")
ctags = q(f"SELECT schema_name, table_name, column_name, tag_name FROM {IS}.column_tags WHERE schema_name IN ({ls})")
ttags = q(f"SELECT schema_name, table_name, tag_name FROM {IS}.table_tags WHERE schema_name IN ({ls})")
tbl_set = {(s, t) for s, t, *_ in tables}
col_class = {(s, t, c) for s, t, c, n in ctags if n.lower() in CLASS_TAGS}
tbl_tagnames = {}
for s, t, n in ttags: tbl_tagnames.setdefault((s, t), set()).add(n.lower())

# --- column detail --------------------------------------------------------------------------------------------------
col_rows = []
for s, t, c, cm in columns:
    if (s, t) not in tbl_set: continue
    det = detect(c)
    prot = (s, t, c) in col_class
    status = ("TAGGED" if prot else "UNTAGGED_SENSITIVE") if det else ("TAGGED" if prot else "NOT_SENSITIVE")
    col_rows.append((LAYERS[s], s, t, c, det, prot, status, bool(cm)))
save(col_rows, "layer string, schema_name string, table_name string, column_name string, detected_category string, "
               "has_class_tag boolean, status string, has_comment boolean", "gov_column_detail")

# --- table detail ---------------------------------------------------------------------------------------------------
tab_rows = []
for s, t, owner, cm in tables:
    cs = [r for r in col_rows if r[1] == s and r[2] == t]
    names = tbl_tagnames.get((s, t), set())
    sens = [r for r in cs if r[4]]
    tab_rows.append((LAYERS[s], s, t, len(cs), len(sens), sum(r[5] for r in sens), owner, bool(owner),
                     "data_steward" in names, "data_classification" in names, bool(cm)))
save(tab_rows, "layer string, schema_name string, table_name string, n_columns int, n_sensitive int, n_sensitive_tagged int, "
               "table_owner string, has_owner boolean, has_steward boolean, has_classification boolean, has_comment boolean",
     "gov_table_detail")

# --- direct write access --------------------------------------------------------------------------------------------
WRITE = ("MODIFY", "ALL PRIVILEGES")
wa, wa_warn = [], None
try:
    for s, t, g, p in q(f"SELECT table_schema, table_name, grantee, privilege_type FROM {IS}.table_privileges WHERE table_schema IN ({ls})"):
        if p in WRITE: wa.append((LAYERS[s], s, f"{s}.{t}", g, p))
    for s, g, p in q(f"SELECT schema_name, grantee, privilege_type FROM {IS}.schema_privileges WHERE schema_name IN ({ls})"):
        if p in WRITE: wa.append((LAYERS[s], s, s, g, p))
    for g, p in q(f"SELECT grantee, privilege_type FROM {IS}.catalog_privileges"):
        if p in WRITE:
            for s, L in LAYERS.items(): wa.append((L, s, CAT, g, p))
except Exception as e:
    wa_warn = f"{type(e).__name__}"
wa = [r for r in wa if r[3] not in allow]
save(wa, "layer string, schema_name string, object string, grantee string, privilege string", "gov_write_access")

# --- sources --------------------------------------------------------------------------------------------------------
src = q(f"SELECT LAYER, SRC_TYPE, COALESCE(SRC_PATH,''), JOB_NAME, TGT_TABLE FROM {CAT}.etl.etl_job "
        f"WHERE LAYER IN ('BRZ','ING') AND ACTIVE_FLG = 1")
save(src, "layer string, src_type string, src_path string, job_name string, tgt_table string", "gov_source_summary")

# --- dq pass rate (latest batch; checks only exist for gold) --------------------------------------------------------
dq = None
try:
    r = q(f"SELECT sum(CASE WHEN STATUS='PASS' THEN 1 ELSE 0 END), count(*) FROM {CAT}.etl.etl_dq_result "
          f"WHERE BATCH_ID = (SELECT BATCH_ID FROM {CAT}.etl.etl_dq_result ORDER BY CREATED_DT DESC LIMIT 1)")[0]
    if r[1]: dq = 100.0 * r[0] / r[1]
except Exception:
    pass

# --- layer score ----------------------------------------------------------------------------------------------------
pct = lambda a, b: 100.0 if not b else 100.0 * a / b
score_rows = []
for s, L in LAYERS.items():
    tb = [r for r in tab_rows if r[1] == s]
    cd = [r for r in col_rows if r[1] == s]
    sens = [r for r in cd if r[4]]
    comp = {
        "sensitive_tag_coverage": pct(sum(r[5] for r in sens), len(sens)),
        "owner_steward": pct(sum(1 for r in tb if r[7] and r[8]), len(tb)),
        "classified_tables": pct(sum(1 for r in tb if r[9]), len(tb)),
        "write_safety": max(0.0, 100.0 - 25.0 * sum(1 for r in wa if r[1] == s)),
        "dq_pass": dq if (L == "GLD" and dq is not None) else None,
        "documentation": pct(sum(r[7] for r in sens), len(sens)),
    }
    used = {k: v for k, v in comp.items() if v is not None}
    overall = sum(WEIGHTS[k] * v for k, v in used.items()) / sum(WEIGHTS[k] for k in used)
    weakest = min(used, key=used.get)
    rag = "RED" if overall < 60 else "AMBER" if overall < 80 else "GREEN"
    score_rows.append((L, len(tb), len(cd), len(sens), sum(1 for r in sens if not r[5]), sum(1 for x in wa if x[1] == s),
                       *[None if comp[k] is None else round(comp[k], 1) for k in WEIGHTS], round(overall, 1), weakest, rag))
save(score_rows, "layer string, n_tables int, n_columns int, n_sensitive int, n_untagged_sensitive int, n_write_violations int, "
                 + ", ".join(f"{k} double" for k in WEIGHTS) + ", overall_score double, weakest_component string, rag string",
     "gov_layer_score")

if wa_warn: print("Warning: privilege views not readable:", wa_warn)
display(spark.table(f"{CAT}.etl.gov_layer_score"))
display(spark.table(f"{CAT}.etl.gov_column_detail").where("status = 'UNTAGGED_SENSITIVE'"))
