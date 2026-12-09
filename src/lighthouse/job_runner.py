"""Run one metadata-driven job (one etl_job row) in-process: read source -> write target -> log.
Used by the orchestrator thread pool (no notebook start-up per job) and by the single-job notebook runner/run_job.py."""
import os
import traceback
from datetime import timedelta

from .controller import Controller, now
from .data_ops import Writer


def _read_jdbc(spark, dbutils, cfg):
    """Incremental pull from Aiven Postgres. SRC_PATH = table, DATE_COLUMN = watermark (timestamptz) column.
    LAST_EXTRACT_DATE is Asia/Saigon wall-clock (+07); a 10 minute overlap guards against clock skew
    (duplicates are harmless: bronze is append, silver keeps the latest row per key)."""
    g = lambda k: dbutils.secrets.get("aiven", k)
    query = f"SELECT * FROM {cfg['SRC_PATH']}"
    wm, last = cfg["DATE_COLUMN"], cfg["LAST_EXTRACT_DATE"]
    if wm and last:
        since = (last - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
        query += f" WHERE {wm} > timestamptz '{since}+07'"
    print(f"[{cfg['JOB_NAME']}] JDBC query: {query}")
    return (spark.read.format("jdbc")
            .option("url", f"jdbc:postgresql://{g('pg_host')}:{g('pg_port')}/{g('pg_db')}?sslmode=require")
            .option("query", query).option("user", g("pg_user")).option("password", g("pg_password"))
            .option("driver", "org.postgresql.Driver").load())


def read_source(spark, dbutils, catalog, cfg, batch_id, sql_dir):
    if cfg["SRC_TYPE"] == "jdbc":
        return _read_jdbc(spark, dbutils, cfg)
    if cfg["SRC_TYPE"] == "file":
        path = f"/Volumes/{catalog}/landing/raw/{cfg['SRC_PATH']}"
        fmt = cfg["SRC_FORMAT"] or "csv"
        rd = spark.read.format(fmt)
        if fmt == "json":
            rd = rd.option("multiLine", "true")        # API files are JSON arrays
        else:                                         # bronze keeps CSV columns as strings; silver casts explicitly
            rd = rd.option("header", "true").option("inferSchema", "false")
        return rd.load(path)
    with open(os.path.join(sql_dir, cfg["SCRIPT"]), encoding="utf-8") as f:
        sql = f.read()
    last = cfg["LAST_EXTRACT_DATE"] or "1900-01-01 00:00:00"
    for k, v in {"@CATALOG": catalog, "@BATCH_ID": str(batch_id), "@LAST_EXTRACT_DATE": str(last),
                 "@PRUNE_DAY": str(cfg["PRUNE_DAY"] or 0)}.items():
        sql = sql.replace(k, v)
    return spark.sql(sql)


def run_job(spark, dbutils, catalog, job_id, batch_id, sql_dir):
    ctl, wr = Controller(spark, catalog), Writer(spark, catalog)
    cfg = ctl.get_job(job_id)
    started = now()
    try:
        ctl.log(cfg, batch_id, "STARTED", f"{cfg['JOB_NAME']} -> {cfg['TGT_SCHEMA']}.{cfg['TGT_TABLE']}")
        df = read_source(spark, dbutils, catalog, cfg, batch_id, sql_dir)
        src_cnt = df.count()
        if cfg["CHECK_DUP"]:
            dups = ctl.check_dup(df, cfg["CHECK_DUP"])
            ctl.log(cfg, batch_id, "SUCCESS" if dups == 0 else "WARNING", f"duplicate keys: {dups}",
                    log_type="CHECK_DUP", src=dups, tgt=0)
        tgt_cnt = wr.write(df, cfg, batch_id)
        ctl.update_last_extract(cfg["JOB_ID"], started)
        ctl.log(cfg, batch_id, "SUCCESS", f"loaded {src_cnt} rows ({cfg['LOAD_TYPE']})", src=src_cnt, tgt=tgt_cnt)
        return {"return_code": 0, "job": cfg["JOB_NAME"], "src": src_cnt, "tgt": tgt_cnt}
    except Exception:
        ctl.log(cfg, batch_id, "FAILED", "job failed", error=traceback.format_exc())
        raise
