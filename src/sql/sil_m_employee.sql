-- HR feed = master snapshot + change files; latest row per employee wins, SCD2 (writer) keeps the history
SELECT TRIM(employee_code) AS employee_code, TRIM(employee_name) AS employee_name, UPPER(TRIM(level)) AS level,
       NULLIF(TRIM(manager_code), '') AS manager_code, TRIM(region) AS region, NULLIF(TRIM(distributor_code), '') AS distributor_code,
       CAST(hire_date AS DATE) AS hire_date, UPPER(TRIM(status)) AS status, LOWER(TRIM(email)) AS email,
       CAST(last_updated AS TIMESTAMP) AS source_updated_ts
FROM @CATALOG.brz.brz_hr_employee
WHERE employee_code IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY employee_code ORDER BY CAST(last_updated AS TIMESTAMP) DESC) = 1
