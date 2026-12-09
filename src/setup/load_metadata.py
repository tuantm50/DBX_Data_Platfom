# Databricks notebook source
# Port of NB_ETL_LOAD_METADATA: merge metadata/etl_job.csv (synced with the bundle) into etl.etl_job
import os
import pandas as pd

dbutils.widgets.text("CATALOG", "workspace")
catalog = dbutils.widgets.get("CATALOG")

csv_path = os.path.abspath("../../metadata/etl_job.csv")
pdf = pd.read_csv(csv_path, dtype=str).where(lambda d: d.notna(), None)
src = spark.createDataFrame(pdf)

from pyspark.sql import functions as F
int_cols = ["JOB_ID", "ACTIVE_FLG", "JOB_ORDER", "PRUNE_DAY"]
for c in int_cols:
    src = src.withColumn(c, F.col(c).cast("int"))
src = src.withColumn("CREATED_DT", F.current_timestamp()).withColumn("LAST_UPDATED_DT", F.current_timestamp())
src.createOrReplaceTempView("src_job")

cols = [c for c in src.columns if c not in ("CREATED_DT", "LAST_EXTRACT_DATE")]
set_clause = ", ".join(f"t.{c} = s.{c}" for c in cols)  # keep LAST_EXTRACT_DATE / CREATED_DT of existing rows
ins_cols = ", ".join(src.columns)
ins_vals = ", ".join(f"s.{c}" for c in src.columns)
spark.sql(f"""
MERGE INTO {catalog}.etl.etl_job t USING src_job s ON t.JOB_ID = s.JOB_ID
WHEN MATCHED THEN UPDATE SET {set_clause}
WHEN NOT MATCHED THEN INSERT ({ins_cols}) VALUES ({ins_vals})""")
# full sync: jobs removed from the CSV must not stay active
spark.sql(f"DELETE FROM {catalog}.etl.etl_job WHERE JOB_ID NOT IN (SELECT JOB_ID FROM src_job)")
display(spark.table(f"{catalog}.etl.etl_job").orderBy("LAYER", "JOB_ORDER"))
