# Databricks notebook source
# Kafka -> bronze (raw). Structured Streaming with Trigger.AvailableNow: each run consumes everything new since the
# checkpoint, then stops (works on serverless). Raw payload is kept as string; parsing/dedup happens in silver.
import os, sys, json, traceback

sys.path.append(os.path.abspath(".."))
from pyspark.sql import functions as F
from lighthouse import Controller
from lighthouse.kafka_utils import kafka_option_sets

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("JOB_ID", "9")          # etl_job row (LAYER=ING) used for logging / lineage
dbutils.widgets.text("BATCH_ID", "manual")
catalog, job_id, batch_id = (dbutils.widgets.get(k) for k in ("CATALOG", "JOB_ID", "BATCH_ID"))

ctl = Controller(spark, catalog)
cfg = ctl.get_job(job_id)
topic = cfg["SRC_PATH"]
target = f"{catalog}.{cfg['TGT_SCHEMA']}.{cfg['TGT_TABLE']}"
ckpt = f"/Volumes/{catalog}/landing/system/checkpoints/{cfg['TGT_TABLE']}"

spark.sql(f"""CREATE TABLE IF NOT EXISTS {target} (
  key STRING, value STRING, topic STRING, partition INT, offset BIGINT, timestamp TIMESTAMP,
  INGEST_TS TIMESTAMP, ETL_BATCH_ID STRING)""")

# COMMAND ----------

def run_stream(opts):
    src = (spark.readStream.format("kafka").options(**opts)
           .option("subscribe", topic).option("startingOffsets", "earliest").option("failOnDataLoss", "false").load())
    out = (src.select(F.col("key").cast("string").alias("key"), F.col("value").cast("string").alias("value"),
                      "topic", "partition", "offset", "timestamp")
              .withColumn("INGEST_TS", F.current_timestamp()).withColumn("ETL_BATCH_ID", F.lit(str(batch_id))))
    q = out.writeStream.option("checkpointLocation", ckpt).trigger(availableNow=True).toTable(target)
    q.awaitTermination()

# COMMAND ----------

ctl.log(cfg, batch_id, "STARTED", f"consume topic {topic} -> {target}")
before = spark.table(target).count()
last_err = None
for opts in kafka_option_sets(dbutils):
    try:
        run_stream(opts)
        last_err = None
        break
    except Exception as e:      # wrong login-module name for this runtime -> try the next variant
        last_err = traceback.format_exc()
if last_err:
    ctl.log(cfg, batch_id, "FAILED", "kafka consume failed", error=last_err)
    raise RuntimeError(last_err[-1500:])

after = spark.table(target).count()
ctl.log(cfg, batch_id, "SUCCESS", f"consumed {after - before} new messages from {topic}", src=after - before, tgt=after)

# COMMAND ----------

dbutils.notebook.exit(json.dumps({"return_code": 0, "topic": topic, "new_messages": after - before, "total": after}))
