SELECT TRIM(account_code) AS account_code, TRIM(account_name) AS account_name, TRIM(account_group) AS account_group,
       TRIM(statement_section) AS statement_section, NULLIF(TRIM(parent_code), '') AS parent_code, UPPER(TRIM(line_type)) AS line_type,
       CAST(sign AS INT) AS sign, CAST(sort_order AS INT) AS sort_order
FROM @CATALOG.brz.brz_erp_account
WHERE account_code IS NOT NULL
