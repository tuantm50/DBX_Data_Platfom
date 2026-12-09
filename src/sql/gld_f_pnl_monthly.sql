-- Monthly P&L by region in long format (one row per account line). Revenue +, costs -, subtotals are included as rows,
-- so SUM(amount) over LEAF accounts = Net Income. Revenue/COGS come from gld_f_sales; opex/other from the ERP feed.
WITH sales AS (
  SELECT date_format(order_date, 'yyyy-MM') AS ym, region, SUM(gross_amount) AS gross, SUM(discount_amount) AS disc, SUM(cogs_amount) AS cogs
  FROM @CATALOG.gld.gld_f_sales GROUP BY 1, 2
),
opex AS (
  SELECT year_month AS ym, region,
         SUM(CASE WHEN account_code = '6100' THEN amount END) AS a6100, SUM(CASE WHEN account_code = '6200' THEN amount END) AS a6200,
         SUM(CASE WHEN account_code = '6300' THEN amount END) AS a6300, SUM(CASE WHEN account_code = '6400' THEN amount END) AS a6400,
         SUM(CASE WHEN account_code = '6500' THEN amount END) AS a6500, SUM(CASE WHEN account_code = '7100' THEN amount END) AS a7100,
         SUM(CASE WHEN account_code = '7200' THEN amount END) AS a7200
  FROM @CATALOG.sil.sil_f_opex_monthly GROUP BY 1, 2
),
w AS (
  SELECT s.ym, s.region,
         CAST(s.gross AS DECIMAL(24,2)) AS v4000, CAST(-s.disc AS DECIMAL(24,2)) AS v4100, CAST(-s.cogs AS DECIMAL(24,2)) AS v5000,
         CAST(-COALESCE(o.a6100, 0) AS DECIMAL(24,2)) AS v6100, CAST(-COALESCE(o.a6200, 0) AS DECIMAL(24,2)) AS v6200,
         CAST(-COALESCE(o.a6300, 0) AS DECIMAL(24,2)) AS v6300, CAST(-COALESCE(o.a6400, 0) AS DECIMAL(24,2)) AS v6400,
         CAST(-COALESCE(o.a6500, 0) AS DECIMAL(24,2)) AS v6500, CAST(COALESCE(o.a7100, 0) AS DECIMAL(24,2)) AS v7100,
         CAST(-COALESCE(o.a7200, 0) AS DECIMAL(24,2)) AS v7200
  FROM sales s LEFT JOIN opex o ON o.ym = s.ym AND o.region = s.region
),
c1 AS (SELECT *, v4000 + v4100 AS v4900, v4000 + v4100 + v5000 AS v5900, v6100 + v6200 + v6300 + v6400 + v6500 AS v6900 FROM w),
c2 AS (SELECT *, v5900 + v6900 AS v7000 FROM c1),
c3 AS (SELECT *, v7000 + v7100 + v7200 AS v7300 FROM c2),
c4 AS (SELECT *, CAST(-ROUND(GREATEST(v7300, 0) * 0.20, 0) AS DECIMAL(24,2)) AS v7400 FROM c3),
c5 AS (SELECT *, v7300 + v7400 AS v7900 FROM c4),
l AS (
  SELECT ym, region, stack(17,
    '4000', CAST(v4000 AS DECIMAL(24,2)), '4100', CAST(v4100 AS DECIMAL(24,2)), '4900', CAST(v4900 AS DECIMAL(24,2)),
    '5000', CAST(v5000 AS DECIMAL(24,2)), '5900', CAST(v5900 AS DECIMAL(24,2)),
    '6100', CAST(v6100 AS DECIMAL(24,2)), '6200', CAST(v6200 AS DECIMAL(24,2)), '6300', CAST(v6300 AS DECIMAL(24,2)),
    '6400', CAST(v6400 AS DECIMAL(24,2)), '6500', CAST(v6500 AS DECIMAL(24,2)), '6900', CAST(v6900 AS DECIMAL(24,2)),
    '7000', CAST(v7000 AS DECIMAL(24,2)), '7100', CAST(v7100 AS DECIMAL(24,2)), '7200', CAST(v7200 AS DECIMAL(24,2)),
    '7300', CAST(v7300 AS DECIMAL(24,2)), '7400', CAST(v7400 AS DECIMAL(24,2)), '7900', CAST(v7900 AS DECIMAL(24,2))
  ) AS (account_code, amount)
  FROM c5
)
SELECT CAST(date_format(to_date(concat(l.ym, '-01')), 'yyyyMMdd') AS INT) AS month_start_date_key,
       to_date(concat(l.ym, '-01')) AS month_start_date, l.ym AS year_month, l.region,
       COALESCE(a.account_key, -1) AS account_key, l.account_code, l.amount
FROM l LEFT JOIN @CATALOG.gld.gld_d_account a ON a.account_code = l.account_code
