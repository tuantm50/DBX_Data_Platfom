# Databricks notebook source
# Plants WEAK POINTS in the sample platform so the audit scorecard has something to find (the proposal calls this the sandbox with
# planted flaws, used to prove each metric works). ACTION=PLANT creates the flaws, ACTION=CLEAN removes them. Only objects prefixed
# `zz_audit_demo_` / the tag below are touched; the dairy tables are not modified. Run dp_audit afterwards.
#   - sil/gld tables with sensitive columns (cccd, phone, email, diagnosis) that have no tag, no mask, no description, no owner tag
#   - a table that breaks the naming convention (no layer prefix) and an unclassified-schema table
#   - two tables with exactly the same structure (duplicate structure)
#   - a gold dim without a *_key column
#   - (optional) DEMO_PRINCIPAL gets MODIFY on a gold table and SELECT on the sensitive table
dbutils.widgets.dropdown("ACTION", "PLANT", ["PLANT", "CLEAN"])
dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("DEMO_PRINCIPAL", "")
action, cat, principal = dbutils.widgets.get("ACTION"), dbutils.widgets.get("CATALOG"), dbutils.widgets.get("DEMO_PRINCIPAL").strip()

TABLES = [
    ("sil", "sil_zz_audit_demo_customer", "customer_id INT, full_name STRING, cccd STRING, phone STRING, email STRING, address STRING, hire_date DATE"),
    ("sil", "sil_zz_audit_demo_patient", "patient_id INT, diagnosis_code STRING, health_plan STRING, contact_phone STRING"),
    ("brz", "zz_audit_demo_raw_dump", "id INT, payload STRING, loaded_at TIMESTAMP"),            # naming: no brz_ prefix
    ("gld", "gld_d_zz_audit_demo_nokey", "name STRING, region STRING, segment STRING"),            # dim without *_key
    ("gld", "gld_f_zz_audit_demo_copy_a", "order_id INT, sku STRING, qty INT, amount DOUBLE"),     # duplicate structure pair
    ("gld", "gld_f_zz_audit_demo_copy_b", "order_id INT, sku STRING, qty INT, amount DOUBLE"),
    ("etl", "zz_audit_demo_scratch", "id INT, note STRING"),                                      # outside the layer convention
]

if action == "PLANT":
    for s, t, ddl in TABLES:
        spark.sql(f"CREATE OR REPLACE TABLE {cat}.{s}.{t} ({ddl}) USING DELTA")
    # a little synthetic data so sizes and 'unused table' sizes are not zero (no real data)
    spark.sql(f"INSERT INTO {cat}.brz.zz_audit_demo_raw_dump SELECT id, repeat('x', 2000), current_timestamp() FROM range(20000)")
    spark.sql(f"INSERT INTO {cat}.sil.sil_zz_audit_demo_customer SELECT id, concat('Customer ', id), concat('0790', id), concat('09', id), concat('c', id, '@example.com'), 'n/a', current_date() FROM range(500)")
    if principal:
        spark.sql(f"GRANT MODIFY ON TABLE {cat}.gld.gld_f_zz_audit_demo_copy_a TO `{principal}`")
        spark.sql(f"GRANT SELECT ON TABLE {cat}.sil.sil_zz_audit_demo_customer TO `{principal}`")
    print("planted", len(TABLES), "tables; run dp_audit next")
else:
    for s, t, _ in TABLES:
        spark.sql(f"DROP TABLE IF EXISTS {cat}.{s}.{t}")
    print("cleaned")
