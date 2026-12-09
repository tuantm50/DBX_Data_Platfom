-- BI aggregate: actual vs target per salesman and month with the full hierarchy attributes (roll up to SS/ASM/RSM in the BI tool).
-- The current month is month-to-date actual vs full-month target, so achievement is partial by design (is_current_month).
WITH act AS (
  SELECT date_format(order_date, 'yyyy-MM') AS ym, hierarchy_key, SUM(net_amount) AS net, SUM(gross_margin_amount) AS gm,
         COUNT(DISTINCT order_id) AS orders, SUM(qty_cases) AS cases
  FROM @CATALOG.gld.gld_f_sales GROUP BY 1, 2
),
tgt AS (
  SELECT year_month AS ym, hierarchy_key, SUM(target_net_amount) AS target_net
  FROM @CATALOG.gld.gld_f_sales_target GROUP BY 1, 2
)
SELECT COALESCE(a.ym, t.ym) AS year_month, COALESCE(a.hierarchy_key, t.hierarchy_key) AS hierarchy_key,
       h.sm_code, h.sm_name, h.ss_code, h.ss_name, h.asm_code, h.asm_name, h.rsm_code, h.rsm_name, h.region,
       COALESCE(a.net, 0) AS actual_net_amount, COALESCE(t.target_net, 0) AS target_net_amount,
       ROUND(100.0 * COALESCE(a.net, 0) / NULLIF(t.target_net, 0), 1) AS achievement_pct,
       COALESCE(a.gm, 0) AS gross_margin_amount, COALESCE(a.orders, 0) AS orders, COALESCE(a.cases, 0) AS qty_cases,
       COALESCE(a.ym, t.ym) = date_format(current_date(), 'yyyy-MM') AS is_current_month
FROM act a FULL OUTER JOIN tgt t ON a.ym = t.ym AND a.hierarchy_key = t.hierarchy_key
LEFT JOIN @CATALOG.gld.gld_d_sales_hierarchy h ON h.hierarchy_key = COALESCE(a.hierarchy_key, t.hierarchy_key)
