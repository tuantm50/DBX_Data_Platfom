# Databricks notebook source
# Aiven Postgres = DMS operational source (public.outlet, public.sales_order), generated from the shared dairy universe
# so every outlet/salesman/distributor/sku code matches the HR, ERP and WMS file feeds.
#   MODE=seed   : drop + recreate both tables and load all history
#   MODE=daily  : append order lines for the days since the last load up to today (used by the daily job)
#   MODE=update : business change from universe.pick_update(): 6 outlets move to another SM (new route),
#                 10 order lines are corrected, and the moved outlets get a new order today from their new SM
# Pure-python pg8000 is used (psycopg2's native libpq aborts the serverless Python process).
import os, ssl, subprocess, sys, time
from datetime import date, datetime, timedelta

sys.path.append(os.path.abspath(".."))
from lighthouse.synth import universe as U

try:
    import pg8000.dbapi as pg
except ImportError:
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pg8000"], check=True)
    import pg8000.dbapi as pg

dbutils.widgets.text("MODE", "seed")
mode = dbutils.widgets.get("MODE")
g = lambda k: dbutils.secrets.get("aiven", k)

# Aiven's server certificate is signed by the project CA, so use an unverified context (== JDBC sslmode=require).
conn = pg.connect(host=g("pg_host"), port=int(g("pg_port")), user=g("pg_user"), password=g("pg_password"),
                  database=g("pg_db"), ssl_context=ssl._create_unverified_context(), timeout=60)
conn.autocommit = True
cur = conn.cursor()


def insert_many(table, cols, rows, batch=400):
    ph = "(" + ",".join(["%s"] * len(cols)) + ")"
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        cur.execute(f"INSERT INTO public.{table} ({','.join(cols)}) VALUES " + ",".join([ph] * len(chunk)),
                    [v for r in chunk for v in r])


def guard(table):
    """Never touch a table this demo did not create: non-empty and not tagged 'dp_demo' -> abort."""
    cur.execute("SELECT to_regclass(%s)", (f"public.{table}",))
    if cur.fetchone()[0] is None:
        return
    cur.execute(f"SELECT count(*) FROM public.{table}")
    rows = cur.fetchone()[0]
    cur.execute("SELECT obj_description(%s::regclass)", (f"public.{table}",))
    if rows > 0 and cur.fetchone()[0] != "dp_demo":
        raise RuntimeError(f"public.{table} has {rows} rows and was not created by this demo - refusing to modify it")


DDL = [
    """CREATE TABLE IF NOT EXISTS public.outlet (
         outlet_code text PRIMARY KEY, outlet_name text, outlet_type text, channel text, tier text, province text,
         district text, address text, lat double precision, lon double precision, route_code text, salesman_code text,
         distributor_code text, open_date date, status text, updated_at timestamptz NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS public.sales_order (
         order_id text, line_no int, order_date date, outlet_code text, salesman_code text, distributor_code text, sku text,
         qty_cases int, qty_units int, unit_price numeric(18,2), gross_amount numeric(18,2), discount_amount numeric(18,2),
         net_amount numeric(18,2), updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (order_id, line_no))""",
]

u = U.build_master()
start, end = U.default_window()

# COMMAND ----------

if mode == "seed":
    for t in ("outlet", "sales_order"):
        guard(t)
        cur.execute(f"DROP TABLE IF EXISTS public.{t}")
    for stmt in DDL:
        cur.execute(stmt)
    for t in ("outlet", "sales_order"):
        cur.execute(f"COMMENT ON TABLE public.{t} IS 'dp_demo'")
    h = U.build_history(u, start, end)
    insert_many("outlet", U.OUTLET_COLS, [[o[c] for c in U.OUTLET_COLS] for o in u.outlets])
    insert_many("sales_order", U.ORDER_COLS, [[o[c] for c in U.ORDER_COLS] for o in h.orders])

elif mode == "daily":
    # append the order lines of the days not loaded yet (last regular order date + 1 .. today); per-day RNG makes them
    # identical to what a full seed would have produced. Update-mode orders (SOU...) are ignored for the watermark.
    guard("sales_order")
    cur.execute("SELECT max(order_date) FROM public.sales_order WHERE order_id NOT LIKE 'SOU%'")
    last = cur.fetchone()[0]
    if last is None:
        raise RuntimeError("sales_order is empty - run MODE=seed first")
    first = last + timedelta(days=1)
    if first > end:
        print(f"already up to date ({last})")
    else:
        h = U.build_history(u, first, end)
        insert_many("sales_order", U.ORDER_COLS, [[o[c] for c in U.ORDER_COLS] for o in h.orders])
        print(f"added {len(h.orders)} order lines for {first} .. {end}")

elif mode == "update":
    for t in ("outlet", "sales_order"):
        guard(t)
    upd = U.pick_update(u)
    recv_route = f"RT-{upd['receiver_sm']}"
    moved = upd["moved_outlets"]
    cur.execute("UPDATE public.outlet SET salesman_code = %s, route_code = %s, updated_at = now() WHERE outlet_code = ANY(%s)",
                (upd["receiver_sm"], recv_route, moved))
    # correct 10 order lines (qty +1 case) -> shows MERGE of changed lines in silver
    cur.execute("""UPDATE public.sales_order SET qty_cases = qty_cases + 1,
                     qty_units = qty_units + qty_units / qty_cases, gross_amount = gross_amount + gross_amount / qty_cases,
                     discount_amount = round((gross_amount + gross_amount / qty_cases) * discount_amount / gross_amount),
                     net_amount = (gross_amount + gross_amount / qty_cases)
                                  - round((gross_amount + gross_amount / qty_cases) * discount_amount / gross_amount),
                     updated_at = now()
                   WHERE (order_id, line_no) IN (SELECT order_id, line_no FROM public.sales_order
                                                 WHERE qty_cases > 0 AND gross_amount > 0 ORDER BY random() LIMIT 10)""")
    # moved outlets order today from their new SM
    stamp = int(time.time())
    p_by_sku = u.product_by_sku
    skus = sorted(p_by_sku)
    new, recv = [], u.employee_by_code[upd["receiver_sm"]]
    for i, oc in enumerate(moved):
        for ln in range(1, 3):
            p = p_by_sku[skus[(i * 7 + ln * 3) % len(skus)]]
            cases = 2 + ln
            units = cases * p["units_per_case"]
            gross = units * p["list_price"]
            disc = round(gross * 0.03)
            new.append([f"SOU{stamp}{i:02d}", ln, date.today(), oc, upd["receiver_sm"], recv["distributor_code"], p["sku"],
                        cases, units, p["list_price"], gross, disc, gross - disc])
    insert_many("sales_order", U.ORDER_COLS, new)
    print("business change:", upd)
else:
    raise ValueError("MODE must be seed, daily or update")

for t in ("outlet", "sales_order"):
    cur.execute(f"SELECT count(*), max(updated_at) FROM public.{t}")
    print(t, cur.fetchone())
conn.close()
