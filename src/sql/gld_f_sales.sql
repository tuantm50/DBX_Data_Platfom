-- Grain: order line. Outlet is joined AS-OF the order date (SCD2); the salesman is the one who took the order.
SELECT CAST(date_format(s.order_date, 'yyyyMMdd') AS INT) AS date_key, s.order_date, s.order_id, s.line_no,
       COALESCE(o.outlet_key, -1)       AS outlet_key,
       COALESCE(h.hierarchy_key, -1)    AS hierarchy_key,
       COALESCE(p.product_key, -1)      AS product_key,
       COALESCE(d.distributor_key, -1)  AS distributor_key,
       COALESCE(h.region, 'Unspecified') AS region,
       s.qty_cases, s.qty_units, s.unit_price, s.gross_amount, s.discount_amount, s.net_amount,
       CAST(s.qty_units * p.std_cost AS DECIMAL(18,2))                    AS cogs_amount,
       CAST(s.net_amount - s.qty_units * p.std_cost AS DECIMAL(18,2))     AS gross_margin_amount
FROM @CATALOG.sil.sil_f_sales_order s
LEFT JOIN @CATALOG.gld.gld_d_outlet o ON o.outlet_code = s.outlet_code
     AND s.order_date >= CAST(o.valid_from AS DATE) AND s.order_date < CAST(o.valid_to AS DATE)
LEFT JOIN @CATALOG.gld.gld_d_sales_hierarchy h ON h.sm_code = s.salesman_code
LEFT JOIN @CATALOG.gld.gld_d_product p ON p.sku = s.sku
LEFT JOIN @CATALOG.gld.gld_d_distributor d ON d.distributor_code = s.distributor_code
