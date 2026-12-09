SELECT TRIM(region) AS region, TRIM(province) AS province, TRIM(district) AS district,
       CAST(province_lat AS DOUBLE) AS province_lat, CAST(province_lon AS DOUBLE) AS province_lon
FROM @CATALOG.brz.brz_dms_geography
WHERE province IS NOT NULL AND district IS NOT NULL
