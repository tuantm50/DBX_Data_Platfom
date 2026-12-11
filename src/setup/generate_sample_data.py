# Databricks notebook source
# File-based source systems of the dairy universe -> /Volumes/<catalog>/landing/raw/<system>/<table>/<table>.csv
#   HRM: hr/employee   ERP: erp/{material,account,opex_monthly,sales_target}   WMS: wms/{warehouse,stock_snapshot}
#   DMS reference: dms/{distributor,geography,visit_plan}
# (outlet + sales_order live in Aiven Postgres: see seed_postgres.py; check-ins in Kafka: simulate_checkins.py)
# MODE=full       : (re)write all feeds
# MODE=daily      : rewrite only the feeds that move with time (stock, visit plan, targets, opex) up to today (Vietnam date)
# MODE=hr_change  : add an HR change file (one SM moves to another SS of the same distributor) -> SCD2 in silver/gold
import csv, os, shutil, sys
from datetime import datetime

sys.path.append(os.path.abspath(".."))
from lighthouse.synth import universe as U

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("MODE", "full")
catalog, mode = dbutils.widgets.get("CATALOG"), dbutils.widgets.get("MODE")
root = f"/Volumes/{catalog}/landing/raw"


def write_csv(path, cols, rows, fname):
    os.makedirs(path, exist_ok=True)
    with open(f"{path}/{fname}", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


u = U.build_master()
start, end = U.default_window()

if mode == "full":
    h = U.build_history(u, start, end)
    for name, (cols, rows) in U.file_feeds(u, h).items():
        d = f"{root}/{name}"
        if os.path.isdir(d):
            shutil.rmtree(d)                      # full snapshot semantics
        write_csv(d, cols, rows, name.split("/")[1] + ".csv")
        print(f"{name}: {len(rows)} rows")
elif mode == "daily":
    # advance the time-dependent feeds to today (stock, visit plan, targets, opex); master feeds and HR change files stay
    h = U.build_history(u, start, end)
    feeds = U.file_feeds(u, h)
    for name in ("wms/stock_snapshot", "dms/visit_plan", "erp/sales_target", "erp/opex_monthly"):
        cols, rows = feeds[name]
        d = f"{root}/{name}"
        if os.path.isdir(d):
            shutil.rmtree(d)
        write_csv(d, cols, rows, name.split("/")[1] + ".csv")
        print(f"{name}: {len(rows)} rows up to {end}")
elif mode == "hr_change":
    upd = U.pick_update(u)
    row = dict(u.employee_by_code[upd["sm_code"]], manager_code=upd["new_ss"],
               last_updated=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    cols = ["employee_code", "employee_name", "level", "manager_code", "region", "distributor_code", "hire_date", "status", "email", "last_updated"]
    write_csv(f"{root}/hr/employee", cols, [[row[c] for c in cols]], f"employee_change_{datetime.now():%Y%m%d%H%M%S}.csv")
    print(f"HR change: {upd['sm_code']} moved {upd['old_ss']} -> {upd['new_ss']} (ASM {upd['new_asm']})")
else:
    raise ValueError("MODE must be full, daily or hr_change")
