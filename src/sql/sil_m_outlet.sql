-- Postgres change feed (bronze is append-only): latest row per outlet; SCD2 (writer) keeps the history
SELECT TRIM(outlet_code) AS outlet_code, TRIM(outlet_name) AS outlet_name, TRIM(outlet_type) AS outlet_type,
       UPPER(TRIM(channel)) AS channel, UPPER(TRIM(tier)) AS tier, TRIM(province) AS province, TRIM(district) AS district,
       TRIM(address) AS address, CAST(lat AS DOUBLE) AS lat, CAST(lon AS DOUBLE) AS lon, TRIM(route_code) AS route_code,
       TRIM(salesman_code) AS salesman_code, TRIM(distributor_code) AS distributor_code,
       CAST(open_date AS DATE) AS open_date, UPPER(TRIM(status)) AS status
FROM @CATALOG.brz.brz_pg_outlet
WHERE outlet_code IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY outlet_code ORDER BY updated_at DESC) = 1
