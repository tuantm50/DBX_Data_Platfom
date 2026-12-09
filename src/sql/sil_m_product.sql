SELECT TRIM(sku) AS sku, TRIM(product_name) AS product_name, TRIM(category) AS category, TRIM(sub_category) AS sub_category,
       TRIM(brand) AS brand, TRIM(pack_type) AS pack_type, CAST(pack_size AS INT) AS pack_size, LOWER(TRIM(size_uom)) AS size_uom,
       CAST(units_per_case AS INT) AS units_per_case, CAST(shelf_life_days AS INT) AS shelf_life_days,
       TRIM(storage_type) AS storage_type, CAST(list_price AS DECIMAL(18,2)) AS list_price, CAST(std_cost AS DECIMAL(18,2)) AS std_cost,
       TRIM(barcode) AS barcode, CAST(launch_date AS DATE) AS launch_date, CAST(active_flag AS INT) AS active_flag
FROM @CATALOG.brz.brz_erp_material
WHERE sku IS NOT NULL
