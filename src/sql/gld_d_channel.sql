SELECT ROW_NUMBER() OVER (ORDER BY channel, outlet_type) AS channel_key, channel AS channel_code,
       CASE channel WHEN 'GT' THEN 'General Trade' WHEN 'MT' THEN 'Modern Trade' WHEN 'HORECA' THEN 'Hotel / Restaurant / Cafe'
                    WHEN 'INSTITUTION' THEN 'Institution' ELSE channel END AS channel_name,
       outlet_type
FROM (SELECT DISTINCT channel, outlet_type FROM @CATALOG.sil.sil_m_outlet)
UNION ALL
SELECT -1, 'UNK', 'Unspecified', 'Unspecified'
