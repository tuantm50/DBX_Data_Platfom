# Databricks notebook source
# Data-quality gate after the gold layer: referential integrity, key uniqueness, hierarchy completeness, stock and P&L
# reconciliation. Each check returns the NUMBER OF VIOLATIONS. HARD failures fail the task; SOFT ones are reported only.
# Results are stored in <catalog>.etl.etl_dq_result.
import json
from datetime import datetime

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("BATCH_ID", "manual")
catalog, batch_id = dbutils.widgets.get("CATALOG"), dbutils.widgets.get("BATCH_ID")
G = f"{catalog}.gld"

checks = []   # (name, group, severity, sql returning one number = violations)


def add(name, group, severity, sql):
    checks.append((name, group, severity, sql))


# --- referential integrity: no fact row may point at the "Unspecified" (-1) member or at a missing dim row ------------
for fact, fks in {
    "gld_f_sales": [("outlet_key", "gld_d_outlet"), ("hierarchy_key", "gld_d_sales_hierarchy"), ("product_key", "gld_d_product"),
                    ("distributor_key", "gld_d_distributor"), ("date_key", "gld_d_date")],
    "gld_f_visit": [("outlet_key", "gld_d_outlet"), ("hierarchy_key", "gld_d_sales_hierarchy"), ("date_key", "gld_d_date")],
    "gld_f_stock_snapshot": [("warehouse_key", "gld_d_warehouse"), ("product_key", "gld_d_product"), ("date_key", "gld_d_date")],
    "gld_f_sales_target": [("hierarchy_key", "gld_d_sales_hierarchy")],
    "gld_f_pnl_monthly": [("account_key", "gld_d_account")],
}.items():
    for fk, dim in fks:
        dim_key = "date_key" if dim == "gld_d_date" else fk
        add(f"fk:{fact}.{fk}->{dim}", "referential", "HARD",
            f"SELECT COUNT(*) FROM {G}.{fact} f WHERE f.{fk} = -1 OR NOT EXISTS (SELECT 1 FROM {G}.{dim} d WHERE d.{dim_key} = f.{fk})")

# --- keys unique / one current version ----------------------------------------------------------------------------------
for dim, key in [("gld_d_product", "product_key"), ("gld_d_outlet", "outlet_key"), ("gld_d_employee", "employee_key"),
                 ("gld_d_sales_hierarchy", "hierarchy_key"), ("gld_d_distributor", "distributor_key"),
                 ("gld_d_warehouse", "warehouse_key"), ("gld_d_geography", "geography_key"), ("gld_d_channel", "channel_key"),
                 ("gld_d_account", "account_key"), ("gld_d_date", "date_key")]:
    add(f"pk_unique:{dim}.{key}", "keys", "HARD", f"SELECT COUNT(*) - COUNT(DISTINCT {key}) FROM {G}.{dim}")
for dim, code in [("gld_d_outlet", "outlet_code"), ("gld_d_employee", "employee_code")]:
    add(f"one_current_version:{dim}", "keys", "HARD",
        f"SELECT COUNT(*) FROM (SELECT {code} FROM {G}.{dim} WHERE is_current AND {code} <> 'UNK' GROUP BY {code} HAVING COUNT(*) <> 1)")

# --- sales hierarchy RSM > ASM > SS > SM --------------------------------------------------------------------------------
add("hierarchy_chain_complete", "hierarchy", "HARD",
    f"SELECT COUNT(*) FROM {G}.gld_d_sales_hierarchy WHERE hierarchy_key <> -1 AND (ss_code = 'UNK' OR asm_code = 'UNK' OR rsm_code = 'UNK' OR ss_code IS NULL OR asm_code IS NULL OR rsm_code IS NULL)")
add("hierarchy_same_region", "hierarchy", "HARD",
    f"SELECT COUNT(*) FROM {G}.gld_d_sales_hierarchy h JOIN {G}.gld_d_employee r ON r.employee_code = h.rsm_code AND r.is_current "
    f"WHERE h.hierarchy_key <> -1 AND r.region <> h.region")
add("current_outlet_has_salesman", "hierarchy", "HARD",
    f"SELECT COUNT(*) FROM {G}.gld_d_outlet WHERE is_current AND outlet_key <> -1 AND hierarchy_key = -1")

# --- facts internal identities ------------------------------------------------------------------------------------------
add("sales_net_identity", "identity", "HARD", f"SELECT COUNT(*) FROM {G}.gld_f_sales WHERE gross_amount - discount_amount <> net_amount")
add("stock_identity", "identity", "HARD",
    f"SELECT COUNT(*) FROM {G}.gld_f_stock_snapshot WHERE closing_cases <> opening_cases + receipt_cases - issue_cases")
add("stock_non_negative", "identity", "HARD", f"SELECT COUNT(*) FROM {G}.gld_f_stock_snapshot WHERE closing_cases < 0")

# --- cross-domain reconciliation ----------------------------------------------------------------------------------------
add("pnl_net_revenue = sales_net", "reconciliation", "HARD", f"""
  SELECT COUNT(*) FROM (SELECT year_month, region, SUM(amount) AS amount FROM {G}.gld_f_pnl_monthly WHERE account_code = '4900' GROUP BY 1, 2) p
  FULL OUTER JOIN (SELECT date_format(order_date, 'yyyy-MM') AS ym, region, SUM(net_amount) AS net FROM {G}.gld_f_sales GROUP BY 1, 2) s
    ON p.year_month = s.ym AND p.region = s.region
  WHERE ABS(COALESCE(p.amount, 0) - COALESCE(s.net, 0)) > 1""")
add("pnl_leaf_sum = net_income", "reconciliation", "HARD", f"""
  SELECT COUNT(*) FROM (
    SELECT p.year_month, p.region, SUM(CASE WHEN a.line_type = 'LEAF' THEN p.amount END) AS leaf_sum,
           SUM(CASE WHEN p.account_code = '7900' THEN p.amount END) AS ni
    FROM {G}.gld_f_pnl_monthly p JOIN {G}.gld_d_account a ON a.account_key = p.account_key GROUP BY 1, 2)
  WHERE ABS(leaf_sum - ni) > 1""")
add("stock_issues = sales (distributor warehouses)", "reconciliation", "SOFT", f"""
  WITH sa AS (SELECT s.date_key, d.warehouse_key, s.product_key, SUM(s.qty_cases) AS c
              FROM {G}.gld_f_sales s JOIN {G}.gld_d_distributor d ON d.distributor_key = s.distributor_key GROUP BY 1, 2, 3),
       st AS (SELECT f.date_key, f.warehouse_key, f.product_key, f.issue_cases FROM {G}.gld_f_stock_snapshot f
              JOIN {G}.gld_d_warehouse w ON w.warehouse_key = f.warehouse_key WHERE w.warehouse_type = 'Distributor')
  SELECT COUNT(*) FROM st FULL OUTER JOIN sa ON st.date_key = sa.date_key AND st.warehouse_key = sa.warehouse_key AND st.product_key = sa.product_key
  WHERE COALESCE(st.issue_cases, 0) <> COALESCE(sa.c, 0)""")
add("achievement_pct within 60-140 (closed months)", "plausibility", "SOFT", f"""
  SELECT COUNT(*) FROM {G}.gld_a_sales_achievement WHERE NOT is_current_month AND target_net_amount > 0
  AND (achievement_pct < 60 OR achievement_pct > 140)""")
add("visits executed <= planned", "plausibility", "SOFT", f"SELECT COUNT(*) FROM {G}.gld_f_visit WHERE executed_flag > planned_flag")

# COMMAND ----------

rows, hard_failed = [], []
for name, group, sev, sql in checks:
    try:
        n = int(spark.sql(sql).collect()[0][0] or 0)
        status, detail = ("PASS" if n == 0 else "FAIL"), ""
    except Exception as e:
        n, status, detail = -1, "FAIL", str(e)[:400]
    rows.append((batch_id, name, group, sev, status, n, detail, datetime.now()))
    if status == "FAIL" and sev == "HARD":
        hard_failed.append(name)

schema = "BATCH_ID string, CHECK_NAME string, CHECK_GROUP string, SEVERITY string, STATUS string, FAILED_COUNT long, DETAIL string, CREATED_DT timestamp"
spark.createDataFrame(rows, schema).write.mode("append").saveAsTable(f"{catalog}.etl.etl_dq_result")
res = spark.createDataFrame(rows, schema).drop("BATCH_ID", "CREATED_DT")
display(res.orderBy("STATUS", "SEVERITY", "CHECK_NAME"))
print(f"{len(rows)} checks, {sum(1 for r in rows if r[4] == 'PASS')} passed, hard failures: {hard_failed}")

# COMMAND ----------

if hard_failed:
    raise RuntimeError(f"Data quality HARD failures: {hard_failed}")
dbutils.notebook.exit(json.dumps({"checks": len(rows), "hard_failed": 0}))
