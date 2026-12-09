SELECT CAST(snapshot_date AS DATE) AS snapshot_date, TRIM(warehouse_code) AS warehouse_code, TRIM(sku) AS sku,
       CAST(opening_cases AS INT) AS opening_cases, CAST(receipt_cases AS INT) AS receipt_cases, CAST(issue_cases AS INT) AS issue_cases,
       CAST(closing_cases AS INT) AS closing_cases, CAST(near_expiry_cases AS INT) AS near_expiry_cases
FROM @CATALOG.brz.brz_wms_stock_snapshot
WHERE snapshot_date IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY snapshot_date, warehouse_code, sku ORDER BY snapshot_date) = 1
