SELECT CAST(`date` AS DATE) AS holiday_date,
       TRIM(name) AS holiday_name,
       TRIM(localName) AS holiday_local_name,
       countryCode AS country_code,
       concat_ws(',', types) AS holiday_type,
       source AS holiday_source
FROM @CATALOG.brz.brz_api_holiday
WHERE `date` IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY CAST(`date` AS DATE), TRIM(name) ORDER BY source) = 1
