# Databricks notebook source
# Run ONE etl_job row on demand (the orchestrator runs jobs in-process via lighthouse.job_runner; this is the manual entry).
import json, os, sys

sys.path.append(os.path.abspath(".."))
from lighthouse.job_runner import run_job

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("JOB_ID", "")
dbutils.widgets.text("BATCH_ID", "manual")
catalog, job_id, batch_id = (dbutils.widgets.get(k) for k in ("CATALOG", "JOB_ID", "BATCH_ID"))

result = run_job(spark, dbutils, catalog, job_id, batch_id, os.path.abspath("../sql"))

# COMMAND ----------

dbutils.notebook.exit(json.dumps(result))
