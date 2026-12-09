-- One row per salesman (SM) with the flattened chain SM -> SS -> ASM -> RSM (current org, Type 1).
-- Use for slicers, roll-ups and row-level security by RSM/ASM. Facts carry hierarchy_key of the SM who did the work.
WITH e AS (SELECT * FROM @CATALOG.sil.sil_m_employee WHERE etl_current_flag = 1)
SELECT ROW_NUMBER() OVER (ORDER BY sm.employee_code) AS hierarchy_key,
       COALESCE(emp.employee_key, -1) AS sm_employee_key,
       sm.employee_code AS sm_code, sm.employee_name AS sm_name,
       ss.employee_code AS ss_code, ss.employee_name AS ss_name,
       asm.employee_code AS asm_code, asm.employee_name AS asm_name,
       rsm.employee_code AS rsm_code, rsm.employee_name AS rsm_name,
       sm.region, COALESCE(d.distributor_key, -1) AS distributor_key, sm.distributor_code,
       sm.status AS sm_status, sm.hire_date AS sm_hire_date,
       concat_ws(' > ', rsm.employee_code, asm.employee_code, ss.employee_code, sm.employee_code) AS hierarchy_path
FROM e sm
LEFT JOIN e ss  ON ss.employee_code  = sm.manager_code
LEFT JOIN e asm ON asm.employee_code = ss.manager_code
LEFT JOIN e rsm ON rsm.employee_code = asm.manager_code
LEFT JOIN @CATALOG.gld.gld_d_distributor d ON d.distributor_code = sm.distributor_code
LEFT JOIN @CATALOG.gld.gld_d_employee emp ON emp.employee_code = sm.employee_code AND emp.is_current
WHERE sm.level = 'SM'
UNION ALL
SELECT -1, -1, 'UNK', 'Unspecified', 'UNK', 'Unspecified', 'UNK', 'Unspecified', 'UNK', 'Unspecified', 'Unspecified', -1,
       CAST(NULL AS STRING), 'Unspecified', CAST(NULL AS DATE), 'Unspecified'
