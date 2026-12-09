-- All employees of all levels, SCD2 versions (valid_from/valid_to). manager_key points at the manager's CURRENT version.
WITH v AS (
  SELECT e.*, ROW_NUMBER() OVER (ORDER BY employee_code, etl_effective_from_ts) AS employee_key
  FROM @CATALOG.sil.sil_m_employee e
),
cur AS (SELECT employee_code, employee_key FROM v WHERE etl_current_flag = 1)
SELECT v.employee_key, v.employee_code, v.employee_name, v.level,
       CASE v.level WHEN 'RSM' THEN 'Regional Sales Manager' WHEN 'ASM' THEN 'Area Sales Manager'
                    WHEN 'SS' THEN 'Sales Supervisor' WHEN 'SM' THEN 'Salesman' END AS role_title,
       CASE v.level WHEN 'RSM' THEN 1 WHEN 'ASM' THEN 2 WHEN 'SS' THEN 3 WHEN 'SM' THEN 4 END AS level_no,
       v.manager_code, COALESCE(m.employee_key, -1) AS manager_key, v.region, v.distributor_code, v.hire_date,
       CAST(FLOOR(months_between(current_date(), v.hire_date)) AS INT) AS tenure_months, v.status, v.email,
       v.etl_effective_from_ts AS valid_from, v.etl_effective_to_ts AS valid_to, v.etl_current_flag = 1 AS is_current
FROM v LEFT JOIN cur m ON m.employee_code = v.manager_code
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'UNK', 'Unspecified', CAST(NULL AS INT), CAST(NULL AS STRING), -1, 'Unspecified',
       CAST(NULL AS STRING), CAST(NULL AS DATE), CAST(NULL AS INT), 'Unspecified', CAST(NULL AS STRING),
       CAST(NULL AS TIMESTAMP), CAST(NULL AS TIMESTAMP), true
