-- Grain: warehouse x SKU x day (quantities in cases). Identity: closing = opening + receipts - issues.
SELECT CAST(date_format(s.snapshot_date, 'yyyyMMdd') AS INT) AS date_key, s.snapshot_date,
       COALESCE(w.warehouse_key, -1) AS warehouse_key, COALESCE(p.product_key, -1) AS product_key,
       s.opening_cases, s.receipt_cases, s.issue_cases, s.closing_cases,
       s.closing_cases * p.units_per_case AS closing_units,
       CAST(s.closing_cases * p.units_per_case * p.std_cost AS DECIMAL(18,2)) AS closing_value,
       s.near_expiry_cases, s.closing_cases = 0 AS stockout_flag,
       ROUND(s.closing_cases / NULLIF(AVG(s.issue_cases) OVER (PARTITION BY s.warehouse_code, s.sku ORDER BY s.snapshot_date
                                       ROWS BETWEEN 13 PRECEDING AND CURRENT ROW), 0), 1) AS days_of_cover
FROM @CATALOG.sil.sil_f_stock_snapshot s
LEFT JOIN @CATALOG.gld.gld_d_warehouse w ON w.warehouse_code = s.warehouse_code
LEFT JOIN @CATALOG.gld.gld_d_product p ON p.sku = s.sku
