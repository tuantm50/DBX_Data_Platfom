SELECT TRIM(warehouse_code) AS warehouse_code, TRIM(warehouse_name) AS warehouse_name, TRIM(warehouse_type) AS warehouse_type,
       TRIM(region) AS region, TRIM(province) AS province, CAST(capacity_cases AS INT) AS capacity_cases,
       TRIM(temperature_zone) AS temperature_zone, NULLIF(TRIM(owner_distributor_code), '') AS owner_distributor_code
FROM @CATALOG.brz.brz_wms_warehouse
WHERE warehouse_code IS NOT NULL
