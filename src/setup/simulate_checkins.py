# Databricks notebook source
# Demo producer: visit check-in events for the last 2 days, built from the REAL planned and executed visits of the dairy
# universe (same salesmen / outlets as the visit plan and Postgres), ~10% re-sent as duplicates for de-duplication in silver.
# Written to Kafka topic visit.checkin with Spark's Kafka sink (no extra libs).
import os, sys
from datetime import timedelta

sys.path.append(os.path.abspath(".."))
from pyspark.sql import functions as F
from lighthouse.kafka_utils import kafka_option_sets
from lighthouse.synth import universe as U

dbutils.widgets.text("TOPIC", "visit.checkin")
dbutils.widgets.text("DAYS_BACK", "1")       # 1 = yesterday + today
topic, days_back = dbutils.widgets.get("TOPIC"), int(dbutils.widgets.get("DAYS_BACK"))

u = U.build_master()
start, end = U.default_window()
h = U.build_history(u, start, end)
events = U.checkin_events(u, h, end - timedelta(days=days_back))
cols = ["event_id", "salesman_code", "outlet_code", "event_ts", "visit_date", "lat", "lon"]
df = spark.createDataFrame([[e[c] for c in cols] for e in events], cols)
msg = df.select(F.col("event_id").alias("key"), F.to_json(F.struct(*cols)).alias("value"))

last_err = None
for opts in kafka_option_sets(dbutils):
    try:
        msg.write.format("kafka").options(**opts).option("topic", topic).save()
        last_err = None
        print(f"sent {len(events)} events ({len({e['event_id'] for e in events})} unique) to {topic}")
        break
    except Exception as e:
        last_err = e
if last_err:
    raise last_err
