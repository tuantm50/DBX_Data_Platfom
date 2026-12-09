-- Calendar dimension 1999-01-01 .. 2027-12-31 generated in SQL (no source table needed) + holiday flag from silver.
-- ISO conventions: week starts Monday, day_of_week_num Mon=1 .. Sun=7, iso_year/iso_week per ISO-8601.
WITH d AS (
  SELECT explode(sequence(DATE'1999-01-01', DATE'2027-12-31', INTERVAL 1 DAY)) AS full_date
),
h AS (
  SELECT holiday_date,
         concat_ws('; ', sort_array(collect_set(holiday_name)))       AS holiday_name,
         concat_ws('; ', sort_array(collect_set(holiday_local_name))) AS holiday_local_name,
         concat_ws('; ', sort_array(collect_set(holiday_type)))       AS holiday_type
  FROM @CATALOG.sil.sil_m_holiday
  GROUP BY holiday_date
),
base AS (
  SELECT d.full_date,
         ((dayofweek(d.full_date) + 5) % 7) + 1                       AS dow,            -- ISO Mon=1..Sun=7
         ((dayofweek(trunc(d.full_date, 'MM')) + 5) % 7) + 1          AS dow_first_of_month,
         CAST(date_trunc('WEEK', d.full_date) AS DATE)                AS wk_start       -- Monday of the week
  FROM d
),
cal AS (
  SELECT
    CAST(date_format(b.full_date, 'yyyyMMdd') AS INT)                  AS date_key,
    b.full_date,
    date_format(b.full_date, 'dd/MM/yyyy')                             AS date_str,
    -- day
    b.dow                                                              AS day_of_week_num,
    date_format(b.full_date, 'EEEE')                                   AS day_name,
    date_format(b.full_date, 'EEE')                                    AS day_short,
    day(b.full_date)                                                   AS day_of_month,
    dayofyear(b.full_date)                                             AS day_of_year,
    -- week (ISO)
    weekofyear(b.full_date)                                            AS iso_week,
    year(date_add(b.wk_start, 3))                                      AS iso_year,        -- year of the week's Thursday
    b.wk_start                                                         AS week_start_date,
    date_add(b.wk_start, 6)                                            AS week_end_date,
    CAST(ceil((day(b.full_date) + b.dow_first_of_month - 1) / 7.0) AS INT) AS week_of_month,
    -- month
    month(b.full_date)                                                 AS month_num,
    date_format(b.full_date, 'MMMM')                                   AS month_name,
    date_format(b.full_date, 'MMM')                                    AS month_short,
    date_format(b.full_date, 'yyyy-MM')                                AS year_month,
    trunc(b.full_date, 'MM')                                           AS month_start_date,
    last_day(b.full_date)                                              AS month_end_date,
    day(last_day(b.full_date))                                         AS days_in_month,
    day(b.full_date) = 1                                               AS is_first_day_of_month,
    b.full_date = last_day(b.full_date)                                AS is_last_day_of_month,
    -- quarter / year
    quarter(b.full_date)                                               AS quarter_num,
    concat('Q', quarter(b.full_date))                                  AS quarter_name,
    concat(year(b.full_date), '-Q', quarter(b.full_date))              AS year_quarter,
    year(b.full_date)                                                  AS year_num,
    (year(b.full_date) % 4 = 0 AND (year(b.full_date) % 100 <> 0 OR year(b.full_date) % 400 = 0)) AS is_leap_year,
    -- flags
    b.dow IN (6, 7)                                                    AS is_weekend,
    h.holiday_date IS NOT NULL                                         AS is_holiday,
    h.holiday_name, h.holiday_local_name, h.holiday_type
  FROM base b LEFT JOIN h ON h.holiday_date = b.full_date
)
SELECT date_key, full_date, date_str, day_of_week_num, day_name, day_short, day_of_month, day_of_year,
       iso_week, iso_year, week_start_date, week_end_date, week_of_month,
       month_num, month_name, month_short, year_month, month_start_date, month_end_date, days_in_month,
       is_first_day_of_month, is_last_day_of_month,
       quarter_num, quarter_name, year_quarter, year_num, is_leap_year,
       is_weekend, is_holiday, holiday_name, holiday_local_name, holiday_type,
       NOT (is_weekend OR is_holiday) AS is_working_day
FROM cal
UNION ALL
-- "unspecified" member for unmatched foreign keys
SELECT -1, CAST(NULL AS DATE), 'Unspecified', CAST(NULL AS INT), 'Unspecified', 'N/A', CAST(NULL AS INT), CAST(NULL AS INT),
       CAST(NULL AS INT), CAST(NULL AS INT), CAST(NULL AS DATE), CAST(NULL AS DATE), CAST(NULL AS INT),
       CAST(NULL AS INT), 'Unspecified', 'N/A', 'Unspecified', CAST(NULL AS DATE), CAST(NULL AS DATE), CAST(NULL AS INT),
       false, false,
       CAST(NULL AS INT), 'Unspecified', 'Unspecified', CAST(NULL AS INT), false,
       false, false, CAST(NULL AS STRING), CAST(NULL AS STRING), CAST(NULL AS STRING),
       false
