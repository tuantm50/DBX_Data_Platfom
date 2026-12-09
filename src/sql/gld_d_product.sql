-- Hierarchy for drill-down: category > sub_category > brand > sku
SELECT ROW_NUMBER() OVER (ORDER BY sku) AS product_key, sku, product_name, category, sub_category, brand, pack_type,
       pack_size, size_uom, concat(pack_size, size_uom) AS pack_size_label, units_per_case, shelf_life_days, storage_type,
       list_price, std_cost, ROUND(100.0 * (list_price - std_cost) / list_price, 2) AS std_margin_pct,
       list_price * units_per_case AS case_list_price, barcode, launch_date, active_flag = 1 AS is_active
FROM @CATALOG.sil.sil_m_product
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'Unspecified', 'Unspecified', 'Unspecified', 'Unspecified', CAST(NULL AS INT), 'Unspecified',
       'Unspecified', CAST(NULL AS INT), CAST(NULL AS INT), 'Unspecified', CAST(NULL AS DECIMAL(18,2)), CAST(NULL AS DECIMAL(18,2)),
       CAST(NULL AS DOUBLE), CAST(NULL AS DECIMAL(18,2)), 'Unspecified', CAST(NULL AS DATE), false
