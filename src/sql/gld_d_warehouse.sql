SELECT ROW_NUMBER() OVER (ORDER BY warehouse_code) AS warehouse_key, warehouse_code, warehouse_name, warehouse_type, region,
       province, capacity_cases, temperature_zone, owner_distributor_code
FROM @CATALOG.sil.sil_m_warehouse
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'Unspecified', 'Unspecified', 'Unspecified', CAST(NULL AS INT), 'Unspecified', CAST(NULL AS STRING)
