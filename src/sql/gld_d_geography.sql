SELECT ROW_NUMBER() OVER (ORDER BY region, province, district) AS geography_key, region, province, district,
       province_lat, province_lon
FROM @CATALOG.sil.sil_m_geography
UNION ALL
SELECT -1, 'Unspecified', 'Unspecified', 'Unspecified', CAST(NULL AS DOUBLE), CAST(NULL AS DOUBLE)
