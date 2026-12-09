-- P&L chart of accounts (statement lines). amount sign convention in gld_f_pnl_monthly: revenue +, costs -, so SUM = profit.
SELECT ROW_NUMBER() OVER (ORDER BY sort_order) AS account_key, account_code, account_name, account_group, statement_section,
       parent_code, line_type, sign, sort_order
FROM @CATALOG.sil.sil_m_account
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'Unspecified', 'Unspecified', CAST(NULL AS STRING), 'UNK', CAST(NULL AS INT), 999
