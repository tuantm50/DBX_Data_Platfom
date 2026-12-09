-- Grain: planned visit (salesman x outlet x day). executed = DMS completion flag (history) OR a Kafka check-in (recent days).
WITH ci AS (
  SELECT visit_date, salesman_code, outlet_code, MIN(event_ts) AS first_checkin_ts, COUNT(*) AS checkin_events
  FROM @CATALOG.sil.sil_f_visit_checkin
  GROUP BY visit_date, salesman_code, outlet_code
)
SELECT CAST(date_format(p.visit_date, 'yyyyMMdd') AS INT) AS date_key, p.visit_date,
       COALESCE(o.outlet_key, -1) AS outlet_key, COALESCE(h.hierarchy_key, -1) AS hierarchy_key,
       p.route_code, p.visit_seq,
       1 AS planned_flag,
       CASE WHEN ci.outlet_code IS NOT NULL THEN 1 ELSE 0 END AS checkin_flag,
       GREATEST(CASE WHEN ci.outlet_code IS NOT NULL THEN 1 ELSE 0 END, p.visited_flag) AS executed_flag,
       ci.first_checkin_ts, COALESCE(ci.checkin_events, 0) AS checkin_events,
       COALESCE(dd.is_working_day, false) AS is_working_day
FROM @CATALOG.sil.sil_f_visit_plan p
LEFT JOIN ci ON ci.visit_date = p.visit_date AND ci.salesman_code = p.salesman_code AND ci.outlet_code = p.outlet_code
LEFT JOIN @CATALOG.gld.gld_d_outlet o ON o.outlet_code = p.outlet_code
     AND p.visit_date >= CAST(o.valid_from AS DATE) AND p.visit_date < CAST(o.valid_to AS DATE)
LEFT JOIN @CATALOG.gld.gld_d_sales_hierarchy h ON h.sm_code = p.salesman_code
LEFT JOIN @CATALOG.gld.gld_d_date dd ON dd.full_date = p.visit_date
