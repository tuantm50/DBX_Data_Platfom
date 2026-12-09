-- BI aggregate: latest stock position per warehouse x product category
WITH latest AS (SELECT MAX(snapshot_date) AS d FROM @CATALOG.gld.gld_f_stock_snapshot)
SELECT s.snapshot_date, w.warehouse_code, w.warehouse_name, w.warehouse_type, w.region, p.category,
       SUM(s.closing_cases) AS closing_cases, SUM(s.closing_value) AS closing_value, SUM(s.near_expiry_cases) AS near_expiry_cases,
       SUM(CASE WHEN s.stockout_flag THEN 1 ELSE 0 END) AS stockout_skus, COUNT(*) AS sku_count,
       ROUND(AVG(s.days_of_cover), 1) AS avg_days_of_cover
FROM @CATALOG.gld.gld_f_stock_snapshot s
JOIN latest ON s.snapshot_date = latest.d
JOIN @CATALOG.gld.gld_d_warehouse w ON w.warehouse_key = s.warehouse_key
JOIN @CATALOG.gld.gld_d_product p ON p.product_key = s.product_key
GROUP BY s.snapshot_date, w.warehouse_code, w.warehouse_name, w.warehouse_type, w.region, p.category
