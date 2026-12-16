# Databricks notebook source
# Demo scenario for the governance board: "sensitive data that is NOT tagged yet".
#   ACTION=BREAK : adds an untagged `phone` column to two tables, removes the tags of a few sensitive columns,
#                  (optional) grants MODIFY on a gold table to DEMO_PRINCIPAL.  Then run dp_tag_report -> board turns red.
#   ACTION=FIX   : re-applies tags (run src/setup/apply_tags.py afterwards, it also tags `phone`) and revokes the grant.
dbutils.widgets.dropdown("ACTION", "BREAK", ["BREAK", "FIX"])
dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("DEMO_PRINCIPAL", "")   # a user / group that exists in the workspace; empty = skip the grant demo
action, catalog, principal = dbutils.widgets.get("ACTION"), dbutils.widgets.get("CATALOG"), dbutils.widgets.get("DEMO_PRINCIPAL").strip()

PHONE_TABLES = [("gld", "gld_d_employee"), ("sil", "sil_m_outlet")]
UNTAG = [("gld", "gld_d_employee", "email"), ("gld", "gld_d_outlet", "lat"), ("sil", "sil_m_employee", "employee_name")]
TAG_NAMES = ["pii", "pii_type", "sensitivity", "geo"]
GRANT_TABLE = f"{catalog}.gld.gld_f_sales"

if action == "BREAK":
    for s, t in PHONE_TABLES:
        cols = [r[0] for r in spark.sql(f"SHOW COLUMNS IN {catalog}.{s}.{t}").collect()]
        if "phone" not in cols:
            spark.sql(f"ALTER TABLE {catalog}.{s}.{t} ADD COLUMNS (phone STRING COMMENT 'demo: sensitive but untagged')")
        print(f"phone column present on {s}.{t} (no tags)")
    for s, t, c in UNTAG:
        have = {r[0] for r in spark.sql(f"SELECT tag_name FROM {catalog}.information_schema.column_tags "
                                        f"WHERE schema_name='{s}' AND table_name='{t}' AND column_name='{c}'").collect()}
        drop = [n for n in TAG_NAMES if n in have]
        if drop:
            spark.sql(f"ALTER TABLE {catalog}.{s}.{t} ALTER COLUMN {c} UNSET TAGS ({', '.join(repr(n) for n in drop)})")
        print(f"untagged {s}.{t}.{c}: removed {drop}")
    if principal:
        spark.sql(f"GRANT MODIFY ON TABLE {GRANT_TABLE} TO `{principal}`")
        print(f"granted MODIFY on {GRANT_TABLE} to {principal}")
    print("Next: run job dp_tag_report, then open the Governance dashboard.")
else:
    if principal:
        spark.sql(f"REVOKE MODIFY ON TABLE {GRANT_TABLE} FROM `{principal}`")
        print(f"revoked MODIFY on {GRANT_TABLE} from {principal}")
    print("Next: run src/setup/apply_tags.py (re-tags columns, incl. phone), then job dp_tag_report.")
