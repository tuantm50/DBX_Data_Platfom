# Databricks notebook source
# Rewrite of NB_ETL_ORCH_MASTER: Fabric runMultiple -> dependency levels + thread pool, jobs run IN-PROCESS
# (lighthouse.job_runner), so there is no notebook start-up cost per job.
import os, sys, json
from concurrent.futures import ThreadPoolExecutor

sys.path.append(os.path.abspath(".."))
from lighthouse import Controller
from lighthouse.job_runner import run_job

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("BATCH_GROUP", "DAILY")
dbutils.widgets.text("LAYER", "BRZ")
dbutils.widgets.text("BATCH_ID", "manual")
dbutils.widgets.text("CONCURRENCY", "6")
catalog, group, layer = (dbutils.widgets.get(k) for k in ("CATALOG", "BATCH_GROUP", "LAYER"))
batch_id, conc = dbutils.widgets.get("BATCH_ID"), int(dbutils.widgets.get("CONCURRENCY"))
sql_dir = os.path.abspath("../sql")

ctl = Controller(spark, catalog)
jobs = ctl.get_jobs(group, layer)
print(f"{layer}: {len(jobs)} active jobs")

# COMMAND ----------

def levels(jobs):
    """Group jobs into dependency levels using DEPENDENCY_JOB (pipe-separated JOB_NAMEs of the same layer)."""
    names = {j["JOB_NAME"]: j for j in jobs}
    deps = {j["JOB_NAME"]: {d.strip() for d in (j["DEPENDENCY_JOB"] or "").split("|") if d.strip() in names} for j in jobs}
    done, out = set(), []
    while len(done) < len(jobs):
        ready = [n for n, d in deps.items() if n not in done and d <= done]
        if not ready:
            raise RuntimeError(f"Circular dependency among: {set(deps) - done}")
        out.append([names[n] for n in ready]); done |= set(ready)
    return out

failed = []
for i, lvl in enumerate(levels(jobs), 1):
    print(f"level {i}: {[j['JOB_NAME'] for j in lvl]}")
    with ThreadPoolExecutor(max_workers=conc) as ex:
        futs = [(j["JOB_NAME"], ex.submit(run_job, spark, dbutils, catalog, j["JOB_ID"], batch_id, sql_dir)) for j in lvl]
    for name, f in futs:
        try:
            r = f.result()
            print(f"  OK {name}: src={r['src']} tgt={r['tgt']}")
        except Exception as e:  # already logged to etl_log by run_job
            failed.append(name); print(f"  FAILED {name}: {str(e)[:300]}")
    if failed:
        break  # do not start downstream levels

if failed:
    raise RuntimeError(f"{layer} failed jobs: {failed}")
dbutils.notebook.exit(json.dumps({"return_code": 0, "layer": layer, "jobs": len(jobs)}))
