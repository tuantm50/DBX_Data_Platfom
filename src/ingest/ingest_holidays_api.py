# Databricks notebook source
# Ingest Vietnam public holidays -> /Volumes/<catalog>/landing/raw/api/holiday/holiday_<year>.json
# Sources: (1) Nager.Date REST API (only fixed-date holidays for VN: 1/1, 30/4, 1/5, 2/9)
#          (2) PyPI `holidays` package, VN calendar (adds lunar holidays: Tet, Hung Kings) - used as the complete base.
# Output rows: date, localName, name, countryCode, types[], source
import json, os, subprocess, sys
from datetime import date
import requests

dbutils.widgets.text("CATALOG", "workspace")
dbutils.widgets.text("FROM_YEAR", "")   # empty -> current year
dbutils.widgets.text("TO_YEAR", "")     # empty -> current year + 1
dbutils.widgets.text("COUNTRY", "VN")
catalog, country = dbutils.widgets.get("CATALOG"), dbutils.widgets.get("COUNTRY")
y0 = int(dbutils.widgets.get("FROM_YEAR") or date.today().year)
y1 = int(dbutils.widgets.get("TO_YEAR") or date.today().year + 1)
out_dir = f"/Volumes/{catalog}/landing/raw/api/holiday"
os.makedirs(out_dir, exist_ok=True)

# COMMAND ----------

try:
    import holidays
except ImportError:
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "holidays"], check=True)
        import holidays
    except Exception as e:  # PyPI unreachable on this workspace
        holidays = None
        print(f"WARNING: 'holidays' package unavailable ({str(e)[:120]}); lunar holidays will be missing")

def from_lib(year):
    if holidays is None:
        return []
    try:
        en = holidays.country_holidays(country, years=year, language="en_US")
    except Exception:
        en = holidays.country_holidays(country, years=year)
    try:
        vi = holidays.country_holidays(country, years=year, language="vi")
    except Exception:
        vi = en
    return [{"date": d.isoformat(), "localName": vi.get(d, n), "name": n, "countryCode": country,
             "types": ["Public"], "source": "holidays_lib"} for d, n in sorted(en.items())]

def from_nager(year):
    url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/{country}"
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=20)
            if r.status_code == 204 or r.status_code == 404:
                return []
            r.raise_for_status()
            return [{"date": h["date"], "localName": h.get("localName"), "name": h.get("name"),
                     "countryCode": h.get("countryCode", country), "types": h.get("types") or ["Public"],
                     "source": "nager_api"} for h in r.json()]
        except Exception as e:
            err = str(e)[:120]
    print(f"  nager {year}: failed ({err})")
    return []

# COMMAND ----------

summary = []
for year in range(y0, y1 + 1):
    base = from_lib(year)
    api = from_nager(year)
    have = {h["date"] for h in base}
    rows = base + [h for h in api if h["date"] not in have]   # lib is the complete base, API fills gaps
    if rows:
        with open(f"{out_dir}/holiday_{year}.json", "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False)
    summary.append((year, len(base), len(api), len(rows)))
    print(f"{year}: lib={len(base)} nager={len(api)} written={len(rows)}")

total = sum(s[3] for s in summary)
if total == 0:
    raise RuntimeError("No holiday data from any source (check outbound access / package install)")
dbutils.notebook.exit(json.dumps({"years": f"{y0}-{y1}", "rows": total}))
