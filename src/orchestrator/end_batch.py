# Databricks notebook source
# Replaces end_batch + SEND_MAIL: summarise the batch into etl_batch and show a result table.
dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("BATCH_GROUP", "DAILY")
dbutils.widgets.text("BATCH_ID", "manual")
catalog, group, batch_id = (dbutils.widgets.get(k) for k in ("CATALOG", "BATCH_GROUP", "BATCH_ID"))

spark.sql(f"DELETE FROM {catalog}.etl.etl_batch WHERE BATCH_ID = '{batch_id}'")
spark.sql(f"""
INSERT INTO {catalog}.etl.etl_batch
SELECT '{group}', '{batch_id}', MIN(CREATED_DT), MAX(CREATED_DT),
       SUM(CASE WHEN LOG_STATUS='SUCCESS' THEN 1 ELSE 0 END),
       SUM(CASE WHEN LOG_STATUS='FAILED' THEN 1 ELSE 0 END),
       CASE WHEN SUM(CASE WHEN LOG_STATUS='FAILED' THEN 1 ELSE 0 END)=0 THEN 'SUCCESS' ELSE 'FAILED' END
FROM {catalog}.etl.etl_log WHERE BATCH_ID = '{batch_id}' AND LOG_TYPE = 'JOB' AND LOG_STATUS IN ('SUCCESS','FAILED')
""")
display(spark.sql(f"""
SELECT j.LAYER, j.JOB_NAME, l.LOG_STATUS, l.CHECK_SRC_VALUE AS src_rows, l.CHECK_TGT_VALUE AS tgt_rows, l.ERROR_MESSAGE
FROM {catalog}.etl.etl_log l JOIN {catalog}.etl.etl_job j USING (JOB_ID)
WHERE l.BATCH_ID = '{batch_id}' AND l.LOG_TYPE='JOB' AND l.LOG_STATUS IN ('SUCCESS','FAILED') ORDER BY j.LAYER, j.JOB_ORDER"""))
