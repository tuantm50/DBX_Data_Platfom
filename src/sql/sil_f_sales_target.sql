SELECT TRIM(year_month) AS year_month, TRIM(salesman_code) AS salesman_code,
       CAST(target_net_amount AS DECIMAL(18,0)) AS target_net_amount
FROM @CATALOG.brz.brz_erp_sales_target
WHERE year_month IS NOT NULL
