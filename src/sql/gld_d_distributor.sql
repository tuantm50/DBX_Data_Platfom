SELECT ROW_NUMBER() OVER (ORDER BY d.distributor_code) AS distributor_key, d.distributor_code, d.distributor_name, d.region,
       d.province, d.distributor_type, d.contract_start, CAST(FLOOR(months_between(current_date(), d.contract_start) / 12) AS INT) AS years_as_partner,
       d.credit_limit, COALESCE(w.warehouse_key, -1) AS warehouse_key, d.warehouse_code, d.status
FROM @CATALOG.sil.sil_m_distributor d
LEFT JOIN @CATALOG.gld.gld_d_warehouse w ON w.warehouse_code = d.warehouse_code
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'Unspecified', 'Unspecified', 'Unspecified', CAST(NULL AS DATE), CAST(NULL AS INT),
       CAST(NULL AS DECIMAL(18,0)), -1, CAST(NULL AS STRING), 'Unspecified'
