"""Ported from NB_ETL_CONTROLLER (LightHouseUtils): job config lookup, logging, reconciliation."""
from datetime import datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Saigon")

LOG_SCHEMA = (
    "BATCH_GROUP string, BATCH_ID string, JOB_ID int, LOG_TYPE string, LOG_STATUS string, "
    "LOG_MESSAGE string, ERROR_MESSAGE string, CHECK_SRC_VALUE string, CHECK_TGT_VALUE string, CREATED_DT timestamp"
)


def now():
    return datetime.now(TZ).replace(tzinfo=None)


class Controller:
    def __init__(self, spark, catalog):
        self.spark = spark
        self.catalog = catalog

    def fq(self, schema, table):
        return f"{self.catalog}.{schema}.{table}"

    # ---- config -------------------------------------------------------
    def get_jobs(self, batch_group, layer):
        df = self.spark.table(self.fq("etl", "etl_job")).where(
            f"ACTIVE_FLG = 1 AND BATCH_GROUP = '{batch_group}' AND LAYER = '{layer}'"
        ).orderBy("JOB_ORDER")
        return [r.asDict() for r in df.collect()]

    def get_job(self, job_id):
        rows = self.spark.table(self.fq("etl", "etl_job")).where(f"JOB_ID = {int(job_id)}").collect()
        if not rows:
            raise ValueError(f"JOB_ID {job_id} not found in etl_job")
        return rows[0].asDict()

    def update_last_extract(self, job_id, ts, retries=6):
        """Parallel jobs update the same Delta table; retry on concurrent-commit conflicts."""
        import random, time
        for attempt in range(retries):
            try:
                self.spark.sql(
                    f"UPDATE {self.fq('etl', 'etl_job')} SET LAST_EXTRACT_DATE = TIMESTAMP'{ts}', "
                    f"LAST_UPDATED_DT = current_timestamp() WHERE JOB_ID = {int(job_id)}"
                )
                return
            except Exception:
                if attempt == retries - 1:
                    raise
                time.sleep(1 + random.random() * 3)

    # ---- logging ------------------------------------------------------
    def log(self, cfg, batch_id, status, message="", error="", log_type="JOB", src=None, tgt=None):
        row = [(cfg.get("BATCH_GROUP"), str(batch_id), int(cfg["JOB_ID"]), log_type, status,
                message, error[:4000] if error else "", None if src is None else str(src),
                None if tgt is None else str(tgt), now())]
        (self.spark.createDataFrame(row, LOG_SCHEMA)
             .write.mode("append").saveAsTable(self.fq("etl", "etl_log")))

    # ---- reconciliation ----------------------------------------------
    def check_dup(self, df, cols):
        """Return number of duplicate keys in df for pipe-separated column list."""
        keys = [c.strip() for c in cols.split("|") if c.strip()]
        return df.groupBy(*keys).count().where("count > 1").count()
