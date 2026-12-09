SELECT TRIM(year_month) AS year_month, TRIM(region) AS region, TRIM(account_code) AS account_code,
       CAST(amount AS DECIMAL(18,0)) AS amount
FROM @CATALOG.brz.brz_erp_opex_monthly
WHERE year_month IS NOT NULL
