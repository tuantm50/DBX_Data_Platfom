# Databricks notebook source
# Column masking for sensitive columns (Unity Catalog column masks). The audit check DS03 measures the share of sensitive columns that
# are masked; this notebook is the platform's own control that raises it. It is NOT part of the audit (the audit stays read-only).
#   ACTION=APPLY  : creates the mask functions in <catalog>.etl and sets a mask on every sensitive column (name policy
#                   metadata/sensitivity_policy.csv or an existing classification tag) of the tables in LAYERS.
#                   Members of the `admins` group see real values; everybody else sees *** (text) or NULL (numbers, dates).
#   ACTION=REMOVE : drops those masks again. The daily ETL runs REMOVE before the gold rebuild and APPLY after the DQ gate, so full
#                   overwrites and merges never run against masked tables.
# Safe to re-run. One failing column is reported and skipped, it does not stop the others.
import os
import re
import pandas as pd

dbutils.widgets.dropdown("ACTION", "APPLY", ["APPLY", "REMOVE"])
dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("LAYERS", "gld")           # comma separated schemas, for example gld,sil
action, cat = dbutils.widgets.get("ACTION"), dbutils.widgets.get("CATALOG")
layers = [x.strip() for x in dbutils.widgets.get("LAYERS").split(",") if x.strip()]
ls = ", ".join(f"'{s}'" for s in layers)
F = f"{cat}.etl"

CLASS_TAGS = ("pii", "pii_type", "pii_direct", "phi", "confidential", "sensitivity", "sensitivity_group", "data_classification")
MASK_FN = {"STRING": "mask_string", "DOUBLE": "mask_double", "FLOAT": "mask_double", "DATE": "mask_date"}

cols = spark.sql(f"SELECT c.table_schema s, c.table_name t, c.column_name c, upper(c.data_type) dt FROM {cat}.information_schema.columns c "
                 f"JOIN {cat}.information_schema.tables x ON x.table_schema = c.table_schema AND x.table_name = c.table_name AND x.table_type <> 'VIEW' "
                 f"WHERE c.table_schema IN ({ls})").collect()
tagged = {(r.schema_name, r.table_name, r.column_name) for r in spark.sql(
    f"SELECT schema_name, table_name, column_name FROM {cat}.information_schema.column_tags WHERE schema_name IN ({ls}) "
    f"AND lower(tag_name) IN ({', '.join(repr(x) for x in CLASS_TAGS)})").collect()}
policy = [p for p in pd.read_csv(os.path.abspath("../../metadata/sensitivity_policy.csv"), dtype=str)["pattern"]]
sensitive = [r for r in cols if (r.s, r.t, r.c) in tagged or any(re.search(p, r.c.lower()) for p in policy)]

# COMMAND ----------

if action == "APPLY":
    for fn, typ, null in (("mask_string", "STRING", "'***'"), ("mask_double", "DOUBLE", "CAST(NULL AS DOUBLE)"), ("mask_date", "DATE", "CAST(NULL AS DATE)")):
        spark.sql(f"CREATE OR REPLACE FUNCTION {F}.{fn}(v {typ}) RETURNS {typ} "
                  f"COMMENT 'Column mask: admins see the value, everybody else sees a masked value' "
                  f"RETURN CASE WHEN is_account_group_member('admins') THEN v ELSE {null} END")

done, skipped = 0, []
for r in sensitive:
    fq = f"{cat}.{r.s}.{r.t}"
    try:
        if action == "APPLY":
            fn = MASK_FN.get(re.sub(r"\(.*", "", r.dt))
            if not fn:
                skipped.append((fq, r.c, f"no mask function for type {r.dt}"))
                continue
            spark.sql(f"ALTER TABLE {fq} ALTER COLUMN `{r.c}` SET MASK {F}.{fn}")
        else:
            spark.sql(f"ALTER TABLE {fq} ALTER COLUMN `{r.c}` DROP MASK")
        done += 1
    except Exception as e:
        msg = str(e)[:140]
        if action == "REMOVE" and ("no mask" in msg.lower() or "not have a mask" in msg.lower()):
            continue
        skipped.append((fq, r.c, msg))

print(f"{action}: {done} columns done in {layers}, {len(skipped)} skipped")
for s in skipped:
    print("  skipped", s)
display(spark.sql(f"SELECT table_schema, table_name, column_name, mask_name FROM {cat}.information_schema.column_masks WHERE table_schema IN ({ls}) ORDER BY 1, 2, 3"))
