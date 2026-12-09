-- Parse raw Kafka JSON, keep only check-ins that match a PLANNED visit (same day, salesman, outlet) - events from an older
-- data universe or for unplanned visits are dropped here - and de-duplicate by event_id (producer retries / re-sends).
WITH parsed AS (
  SELECT from_json(value, 'event_id STRING, salesman_code STRING, outlet_code STRING, event_ts STRING, visit_date STRING, lat DOUBLE, lon DOUBLE') AS e,
         `timestamp` AS kafka_ts, `offset` AS kafka_offset
  FROM @CATALOG.brz.brz_kafka_visit_checkin
  WHERE topic = 'visit.checkin'
)
SELECT e.event_id, e.salesman_code, e.outlet_code, to_timestamp(e.event_ts) AS event_ts,
       CAST(e.visit_date AS DATE) AS visit_date, e.lat, e.lon, kafka_ts
FROM parsed
WHERE e.event_id IS NOT NULL
  AND EXISTS (SELECT 1 FROM @CATALOG.sil.sil_f_visit_plan p
              WHERE p.visit_date = CAST(e.visit_date AS DATE) AND p.salesman_code = e.salesman_code AND p.outlet_code = e.outlet_code)
QUALIFY ROW_NUMBER() OVER (PARTITION BY e.event_id ORDER BY kafka_offset) = 1
