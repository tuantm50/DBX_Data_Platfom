-- Latest version of each order line from the Postgres change feed
SELECT TRIM(order_id) AS order_id, CAST(line_no AS INT) AS line_no, CAST(order_date AS DATE) AS order_date,
       TRIM(outlet_code) AS outlet_code, TRIM(salesman_code) AS salesman_code, TRIM(distributor_code) AS distributor_code,
       TRIM(sku) AS sku, CAST(qty_cases AS INT) AS qty_cases, CAST(qty_units AS INT) AS qty_units,
       CAST(unit_price AS DECIMAL(18,2)) AS unit_price, CAST(gross_amount AS DECIMAL(18,2)) AS gross_amount,
       CAST(discount_amount AS DECIMAL(18,2)) AS discount_amount, CAST(net_amount AS DECIMAL(18,2)) AS net_amount
FROM @CATALOG.brz.brz_pg_sales_order
WHERE order_id IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY order_id, line_no ORDER BY updated_at DESC) = 1
