-- Grain: salesman x month (net revenue target from the ERP planning feed)
SELECT CAST(date_format(to_date(concat(t.year_month, '-01')), 'yyyyMMdd') AS INT) AS month_start_date_key,
       to_date(concat(t.year_month, '-01')) AS month_start_date, t.year_month,
       COALESCE(h.hierarchy_key, -1) AS hierarchy_key, t.target_net_amount
FROM @CATALOG.sil.sil_f_sales_target t
LEFT JOIN @CATALOG.gld.gld_d_sales_hierarchy h ON h.sm_code = t.salesman_code
