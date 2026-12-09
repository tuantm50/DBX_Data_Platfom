-- BI aggregate: one row per month x region with the main P&L lines and margins
WITH p AS (
  SELECT year_month, month_start_date, region,
         SUM(CASE WHEN account_code = '4000' THEN amount END) AS gross_revenue, SUM(CASE WHEN account_code = '4100' THEN amount END) AS discounts,
         SUM(CASE WHEN account_code = '4900' THEN amount END) AS net_revenue, SUM(CASE WHEN account_code = '5000' THEN amount END) AS cogs,
         SUM(CASE WHEN account_code = '5900' THEN amount END) AS gross_profit, SUM(CASE WHEN account_code = '6900' THEN amount END) AS total_opex,
         SUM(CASE WHEN account_code = '7000' THEN amount END) AS operating_profit, SUM(CASE WHEN account_code = '7300' THEN amount END) AS profit_before_tax,
         SUM(CASE WHEN account_code = '7400' THEN amount END) AS income_tax, SUM(CASE WHEN account_code = '7900' THEN amount END) AS net_income
  FROM @CATALOG.gld.gld_f_pnl_monthly GROUP BY year_month, month_start_date, region
)
SELECT p.*, ROUND(100.0 * gross_profit / NULLIF(net_revenue, 0), 1) AS gross_margin_pct,
       ROUND(100.0 * operating_profit / NULLIF(net_revenue, 0), 1) AS operating_margin_pct,
       ROUND(100.0 * net_income / NULLIF(net_revenue, 0), 1) AS net_margin_pct,
       year_month = date_format(current_date(), 'yyyy-MM') AS is_current_month
FROM p
