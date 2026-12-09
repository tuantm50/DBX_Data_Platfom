SELECT TRIM(distributor_code) AS distributor_code, TRIM(distributor_name) AS distributor_name, TRIM(region) AS region,
       TRIM(province) AS province, TRIM(distributor_type) AS distributor_type, CAST(contract_start AS DATE) AS contract_start,
       CAST(credit_limit AS DECIMAL(18,0)) AS credit_limit, TRIM(warehouse_code) AS warehouse_code, UPPER(TRIM(status)) AS status
FROM @CATALOG.brz.brz_dms_distributor
WHERE distributor_code IS NOT NULL
