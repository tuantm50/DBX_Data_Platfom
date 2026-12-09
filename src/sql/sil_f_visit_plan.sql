SELECT CAST(visit_date AS DATE) AS visit_date, TRIM(salesman_code) AS salesman_code, TRIM(outlet_code) AS outlet_code,
       TRIM(route_code) AS route_code, CAST(visit_seq AS INT) AS visit_seq, CAST(visited_flag AS INT) AS visited_flag
FROM @CATALOG.brz.brz_dms_visit_plan
WHERE visit_date IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY visit_date, salesman_code, outlet_code ORDER BY visit_seq) = 1
