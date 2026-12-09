-- SCD2 outlet dimension: one row per outlet VERSION (valid_from/valid_to, is_current). Facts join as-of the transaction date.
WITH v AS (
  SELECT o.*, ROW_NUMBER() OVER (ORDER BY outlet_code, etl_effective_from_ts) AS outlet_key
  FROM @CATALOG.sil.sil_m_outlet o
)
SELECT v.outlet_key, v.outlet_code, v.outlet_name, v.outlet_type, v.channel, COALESCE(c.channel_key, -1) AS channel_key, v.tier,
       v.province, v.district, COALESCE(g.geography_key, -1) AS geography_key, COALESCE(g.region, 'Unspecified') AS region,
       v.address, v.lat, v.lon, v.route_code, v.salesman_code, COALESCE(h.hierarchy_key, -1) AS hierarchy_key,
       v.distributor_code, COALESCE(d.distributor_key, -1) AS distributor_key, v.open_date,
       CAST(FLOOR(months_between(current_date(), v.open_date)) AS INT) AS outlet_age_months, v.status,
       v.etl_effective_from_ts AS valid_from, v.etl_effective_to_ts AS valid_to, v.etl_current_flag = 1 AS is_current
FROM v
LEFT JOIN @CATALOG.gld.gld_d_channel c ON c.outlet_type = v.outlet_type AND c.channel_code = v.channel
LEFT JOIN @CATALOG.gld.gld_d_geography g ON g.province = v.province AND g.district = v.district
LEFT JOIN @CATALOG.gld.gld_d_sales_hierarchy h ON h.sm_code = v.salesman_code
LEFT JOIN @CATALOG.gld.gld_d_distributor d ON d.distributor_code = v.distributor_code
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'Unspecified', 'UNK', -1, 'Unspecified', 'Unspecified', 'Unspecified', -1, 'Unspecified',
       CAST(NULL AS STRING), CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE), CAST(NULL AS STRING), CAST(NULL AS STRING), -1,
       CAST(NULL AS STRING), -1, CAST(NULL AS DATE), CAST(NULL AS INT), 'Unspecified',
       CAST(NULL AS TIMESTAMP), CAST(NULL AS TIMESTAMP), true
