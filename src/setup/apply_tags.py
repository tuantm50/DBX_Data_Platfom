# Databricks notebook source
# Manual tagging + classification demo for Unity Catalog (Free Edition has no automatic data classification,
# so the PII / classification tags are set by hand here). Safe to re-run: SET TAGS overwrites the same keys.
#   1. table tags    : data_domain, data_layer, data_classification
#   2. column tags   : pii, pii_type, sensitivity  (on the columns that hold personal or location data)
#   3. comments      : short business descriptions on the classified columns
# After it runs, check the result with the query at the bottom (information_schema.column_tags).

dbutils.widgets.text("CATALOG", "workspace")
catalog = dbutils.widgets.get("CATALOG")

# --- 1. table-level classification ------------------------------------------------------------------------------
TABLE_TAGS = [
    ("sil", "sil_m_employee", {"data_domain": "sales_org", "data_layer": "silver", "data_classification": "confidential"}),
    ("sil", "sil_m_outlet",   {"data_domain": "sales_master", "data_layer": "silver", "data_classification": "internal"}),
    ("gld", "gld_d_employee", {"data_domain": "sales_org", "data_layer": "gold", "data_classification": "confidential"}),
    ("gld", "gld_d_outlet",   {"data_domain": "sales_master", "data_layer": "gold", "data_classification": "internal"}),
    ("gld", "gld_f_sales",    {"data_domain": "sales", "data_layer": "gold", "data_classification": "internal"}),
]

# --- 2. column-level classification --------------------------------------------------------------------------------
# (schema, table, column, tags)
COLUMN_TAGS = [
    ("sil", "sil_m_employee", "email",         {"pii": "true", "pii_type": "email",    "sensitivity": "high"}),
    ("sil", "sil_m_employee", "employee_name", {"pii": "true", "pii_type": "name",     "sensitivity": "medium"}),
    ("sil", "sil_m_employee", "hire_date",     {"pii": "false", "sensitivity": "low"}),
    ("sil", "sil_m_outlet",   "address",       {"pii": "true", "pii_type": "address",  "sensitivity": "medium"}),
    ("sil", "sil_m_outlet",   "lat",           {"pii": "false", "sensitivity": "medium", "geo": "precise"}),
    ("sil", "sil_m_outlet",   "lon",           {"pii": "false", "sensitivity": "medium", "geo": "precise"}),
    ("gld", "gld_d_employee", "email",         {"pii": "true", "pii_type": "email",    "sensitivity": "high"}),
    ("gld", "gld_d_employee", "employee_name", {"pii": "true", "pii_type": "name",     "sensitivity": "medium"}),
    ("gld", "gld_d_outlet",   "address",       {"pii": "true", "pii_type": "address",  "sensitivity": "medium"}),
    ("gld", "gld_d_outlet",   "lat",           {"pii": "false", "sensitivity": "medium", "geo": "precise"}),
    ("gld", "gld_d_outlet",   "lon",           {"pii": "false", "sensitivity": "medium", "geo": "precise"}),
]

# --- 3. business comments on the classified columns ----------------------------------------------------------------
COMMENTS = [
    ("gld", "gld_d_employee", "email",    "Email công việc của nhân viên bán hàng (PII, chỉ dùng nội bộ)"),
    ("gld", "gld_d_outlet",   "address",  "Địa chỉ điểm bán (PII ở mức doanh nghiệp, không phải cá nhân)"),
    ("gld", "gld_d_outlet",   "lat",      "Vĩ độ điểm bán, dùng cho bản đồ"),
]

# owner / steward on every classified table (the governance board counts a table only when both exist)
for _s, _t, _tags in TABLE_TAGS:
    _tags.setdefault("data_owner", "data_platform_team")
    _tags.setdefault("data_steward", "tuantm50")

# phone is only tagged if the column exists (governance_demo.py adds it untagged on purpose)
def _has_col(schema, table, column):
    return spark.sql(f"SHOW COLUMNS IN {catalog}.{schema}.{table}").where(f"col_name = '{column}'").count() > 0
COLUMN_TAGS += [(s, t, "phone", {"pii": "true", "pii_type": "phone", "sensitivity": "high"})
                for s, t in (("gld", "gld_d_employee"), ("sil", "sil_m_outlet")) if _has_col(s, t, "phone")]

def tag_clause(tags):
    return ", ".join(f"'{k}' = '{v}'" for k, v in tags.items())

# COMMAND ----------

for schema, table, tags in TABLE_TAGS:
    spark.sql(f"ALTER TABLE {catalog}.{schema}.{table} SET TAGS ({tag_clause(tags)})")
    print(f"table tags  {schema}.{table}: {tags}")

for schema, table, column, tags in COLUMN_TAGS:
    spark.sql(f"ALTER TABLE {catalog}.{schema}.{table} ALTER COLUMN {column} SET TAGS ({tag_clause(tags)})")
    print(f"column tags {schema}.{table}.{column}: {tags}")

for schema, table, column, text in COMMENTS:
    escaped = text.replace("'", "''")
    spark.sql(f"ALTER TABLE {catalog}.{schema}.{table} ALTER COLUMN {column} COMMENT '{escaped}'")
    print(f"comment     {schema}.{table}.{column}")

# COMMAND ----------

# Demo check: which columns carry PII? (run this part on its own in the SQL editor to show the result)
display(spark.sql(f"""
  SELECT schema_name, table_name, column_name, tag_name, tag_value
  FROM {catalog}.information_schema.column_tags
  WHERE tag_name IN ('pii', 'pii_type', 'sensitivity')
  ORDER BY schema_name, table_name, column_name, tag_name
"""))
