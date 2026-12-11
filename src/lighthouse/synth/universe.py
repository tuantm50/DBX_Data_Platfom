"""Deterministic synthetic universe for a (fictional) Vietnamese dairy company.

One universe -> many source systems. Every seeder (file feeds, Postgres, Kafka) imports this module, so all codes
and relationships match (employee hierarchy, outlet ownership, distributor stock, sales, targets, opex).
Pure standard library on purpose: runs locally, in notebooks and in tests.

Randomness: master data uses Random(SEED); every day / entity uses its own Random(f"{seed}:{tag}:{key}") so the history
of a given date is identical no matter on which day (or in which window) the generator runs.
"""
import calendar
import math
import random
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

SEED = 2026
LOT_DC, LOT_DIST = 50, 10          # replenishment lot sizes in cases
ICT = timezone(timedelta(hours=7))

GEO = {
    "North": [("Ha Noi", 21.03, 105.85, ["Ba Dinh", "Dong Da", "Cau Giay"]),
              ("Hai Phong", 20.86, 106.68, ["Hong Bang", "Le Chan", "Ngo Quyen"])],
    "Central": [("Da Nang", 16.05, 108.20, ["Hai Chau", "Thanh Khe", "Son Tra"]),
                ("Hue", 16.46, 107.59, ["Phu Nhuan", "Vinh Ninh", "Thuan Hoa"])],
    "South": [("Ho Chi Minh", 10.78, 106.70, ["Quan 1", "Quan 3", "Binh Thanh"]),
              ("Can Tho", 10.03, 105.78, ["Ninh Kieu", "Binh Thuy", "Cai Rang"])],
}
FAMILY = ["Nguyen", "Tran", "Le", "Pham", "Hoang", "Vu", "Dang", "Bui", "Do", "Ngo"]
MIDDLE = ["Van", "Thi", "Minh", "Quoc", "Thanh", "Ngoc", "Huu", "Duc"]
GIVEN = ["An", "Binh", "Chi", "Dung", "Giang", "Ha", "Hung", "Khanh", "Lan", "Linh", "Long", "Mai", "Nam", "Phuc",
         "Quang", "Son", "Thao", "Trang", "Tuan", "Vy"]

# outlet type -> (channel, weight, tier weights A/B/C)
OUTLET_TYPES = {
    "Grocery Store":      ("GT", 40, (0.10, 0.50, 0.40)),
    "Mini Mart":          ("GT", 15, (0.25, 0.55, 0.20)),
    "Baby & Mom Shop":    ("GT", 8, (0.20, 0.50, 0.30)),
    "Pharmacy":           ("GT", 5, (0.10, 0.50, 0.40)),
    "Supermarket":        ("MT", 6, (0.70, 0.25, 0.05)),
    "Convenience Store":  ("MT", 10, (0.45, 0.45, 0.10)),
    "Restaurant & Cafe":  ("HORECA", 10, (0.15, 0.50, 0.35)),
    "School Canteen":     ("INSTITUTION", 6, (0.20, 0.60, 0.20)),
}
CATEGORIES = ["Fresh Milk", "UHT Milk", "Yogurt", "Drinking Yogurt", "Condensed Milk", "Powdered Milk", "Cheese & Butter"]
CAT_WEIGHTS = {  # outlet type -> weight per category (same order as CATEGORIES)
    "Grocery Store":     (1, 4, 1.5, 2, 2, 1, 0.3),
    "Mini Mart":         (1.5, 4, 2.5, 2.5, 1.5, 1, 0.6),
    "Baby & Mom Shop":   (0.5, 2, 1, 1, 0.5, 5, 0.3),
    "Pharmacy":          (0.2, 1, 0.5, 0.5, 0.3, 4, 0.2),
    "Supermarket":       (2, 4, 3, 3, 1, 2, 2),
    "Convenience Store": (2, 3, 3, 3, 1, 0.5, 1),
    "Restaurant & Cafe": (1, 2, 1, 1, 4, 0.2, 2),
    "School Canteen":    (2, 5, 3, 3, 0.2, 0.1, 0.2),
}
BASE_DISCOUNT = {"GT": 0.03, "MT": 0.06, "HORECA": 0.04, "INSTITUTION": 0.05}

# P&L chart of accounts: code, name, group, section, parent, line_type, sign, sort
ACCOUNTS = [
    ("4000", "Gross Revenue", "Revenue", "Revenue", "4900", "LEAF", 1, 10),
    ("4100", "Sales Discounts", "Revenue", "Revenue", "4900", "LEAF", -1, 20),
    ("4900", "Net Revenue", "Revenue", "Revenue", "", "SUBTOTAL", 1, 30),
    ("5000", "Cost of Goods Sold", "Cost of Sales", "Cost of Sales", "5900", "LEAF", -1, 40),
    ("5900", "Gross Profit", "Margin", "Margin", "", "SUBTOTAL", 1, 50),
    ("6100", "Salary & Benefits", "Operating Expense", "Opex", "6900", "LEAF", -1, 60),
    ("6200", "Logistics & Distribution", "Operating Expense", "Opex", "6900", "LEAF", -1, 70),
    ("6300", "Marketing & Promotion", "Operating Expense", "Opex", "6900", "LEAF", -1, 80),
    ("6400", "Admin & Office", "Operating Expense", "Opex", "6900", "LEAF", -1, 90),
    ("6500", "Depreciation", "Operating Expense", "Opex", "6900", "LEAF", -1, 100),
    ("6900", "Total Operating Expense", "Operating Expense", "Opex", "", "SUBTOTAL", -1, 110),
    ("7000", "Operating Profit", "Margin", "Operating Profit", "", "SUBTOTAL", 1, 120),
    ("7100", "Other Income", "Non-operating", "Non-operating", "7300", "LEAF", 1, 130),
    ("7200", "Interest Expense", "Non-operating", "Non-operating", "7300", "LEAF", -1, 140),
    ("7300", "Profit Before Tax", "Margin", "Profit Before Tax", "", "SUBTOTAL", 1, 150),
    ("7400", "Income Tax", "Tax", "Tax", "7900", "LEAF", -1, 160),
    ("7900", "Net Income", "Margin", "Net Income", "", "SUBTOTAL", 1, 170),
]


def _rng(*parts):
    return random.Random(":".join(str(p) for p in parts))


def _name(rng):
    return f"{rng.choice(FAMILY)} {rng.choice(MIDDLE)} {rng.choice(GIVEN)}"


def _products(rng):
    P = []

    def add(cat, sub, brand, name, ptype, size, uom, upc, shelf, storage, price):
        i = len(P) + 1
        cost = round(price * rng.uniform(0.58, 0.70) / 100) * 100
        P.append(dict(sku=f"SKU{i:04d}", product_name=name, category=cat, sub_category=sub, brand=brand,
                      pack_type=ptype, pack_size=size, size_uom=uom, units_per_case=upc, shelf_life_days=shelf,
                      storage_type=storage, list_price=price, std_cost=cost, barcode=f"893{600000000 + i * 37:010d}",
                      launch_date=date(2017 + (i % 8), 1 + (i % 12), 1).isoformat(), active_flag=1))

    for var in ("Plain", "Low Fat"):
        for size, upc, price, pt in ((180, 24, 9000, "Bottle"), (450, 12, 20000, "Bottle"), (950, 12, 38000, "Carton")):
            add("Fresh Milk", "Pasteurized Milk", "MilkyDay", f"MilkyDay Fresh Milk {var} {size}ml", pt, size, "ml", upc, 7, "Chilled", price)
    for fl in ("Full Cream", "Low Fat", "Chocolate", "Strawberry"):
        for size, upc, price, pt in ((180, 48, 8000, "Carton"), (1000, 12, 32000, "Carton")):
            brand = "MilkyDay" if fl in ("Full Cream", "Low Fat") else "Green Meadow"
            add("UHT Milk", "UHT Flavoured" if fl in ("Chocolate", "Strawberry") else "UHT Plain", brand,
                f"{brand} UHT Milk {fl} {size}ml", pt, size, "ml", upc, 180, "Ambient", price)
    for fl in ("Plain", "Sweetened", "Strawberry", "Peach", "Greek"):
        add("Yogurt", "Spoon Yogurt", "Green Meadow", f"Green Meadow Yogurt {fl} 100g", "Cup", 100, "g", 48, 30, "Chilled",
            7000 if fl != "Greek" else 12000)
    for fl in ("Original", "Strawberry", "Blueberry", "Orange"):
        for size, upc, price in ((100, 48, 6000), (180, 24, 9500)):
            add("Drinking Yogurt", "Drinking Yogurt", "Green Meadow", f"Green Meadow Drinking Yogurt {fl} {size}ml", "Bottle", size, "ml", upc, 30, "Chilled", price)
    for nm, size, upc, price, pt in (("Sweetened Creamer", 380, 48, 24000, "Can"), ("Sweetened Creamer", 1000, 12, 55000, "Can"), ("Squeeze Tube", 200, 48, 17000, "Tube")):
        add("Condensed Milk", "Condensed Milk", "Sunny Farm", f"Sunny Farm Condensed Milk {nm} {size}g", pt, size, "g", upc, 540, "Ambient", price)
    for nm, size, upc, price in (("Kids", 900, 12, 285000), ("Kids", 400, 24, 135000), ("Adult", 900, 12, 320000),
                                 ("Infant Stage 1", 400, 24, 210000), ("Infant Stage 2", 900, 12, 395000)):
        add("Powdered Milk", "Formula Milk" if "Infant" in nm else "Milk Powder", "BabyCow", f"BabyCow {nm} Milk Powder {size}g", "Can", size, "g", upc, 720, "Ambient", price)
    for nm, sub, size, upc, price, pt in (("Cheese Slices", "Cheese", 200, 24, 62000, "Pack"), ("Block Cheese", "Cheese", 250, 24, 78000, "Block"),
                                          ("Cream Cheese", "Cheese", 150, 24, 54000, "Tub"), ("Butter", "Butter", 200, 24, 69000, "Block")):
        add("Cheese & Butter", sub, "Sunny Farm", f"Sunny Farm {nm} {size}g", pt, size, "g", upc, 120, "Chilled", price)
    return P


class Universe:
    pass


def build_master(seed=SEED):
    """Master data: geography, distributors, warehouses, employees (RSM>ASM>SS>SM), products, outlets."""
    rng = _rng(seed, "master")
    u = Universe()
    u.seed = seed
    u.geography = [dict(region=r, province=p, district=d, province_lat=lat, province_lon=lon)
                   for r, provs in GEO.items() for p, lat, lon, ds in provs for d in ds]
    u.products = _products(rng)

    # distributors (4 per region) and warehouses (3 regional DC + 1 per distributor)
    u.distributors, u.warehouses = [], []
    for r, provs in GEO.items():
        u.warehouses.append(dict(warehouse_code=f"WH-DC-{r[0]}", warehouse_name=f"{r} Regional Distribution Center",
                                 warehouse_type="Regional DC", region=r, province=provs[0][0], capacity_cases=60000,
                                 temperature_zone="Chilled + Ambient", owner_distributor_code=""))
        for j in range(4):
            n = len(u.distributors) + 1
            prov = provs[j % 2][0]
            code = f"NPP{n:03d}"
            u.distributors.append(dict(distributor_code=code, distributor_name=f"{prov} Dairy Distribution {j + 1} Co.",
                                       region=r, province=prov, distributor_type=rng.choice(["Exclusive", "Multi-brand"]),
                                       contract_start=date(2015 + rng.randint(0, 8), rng.randint(1, 12), 1).isoformat(),
                                       credit_limit=rng.choice([500, 800, 1200, 2000]) * 1_000_000,
                                       warehouse_code=f"WH-{code}", status="A"))
            u.warehouses.append(dict(warehouse_code=f"WH-{code}", warehouse_name=f"{code} Warehouse", warehouse_type="Distributor",
                                     region=r, province=prov, capacity_cases=rng.choice([6000, 9000, 12000]),
                                     temperature_zone="Chilled + Ambient", owner_distributor_code=code))
    dists_by_region = defaultdict(list)
    for d in u.distributors:
        dists_by_region[d["region"]].append(d["distributor_code"])

    # employees: 1 RSM / 3 ASM / 9 SS / 36 SM per region
    u.employees = []
    cnt = defaultdict(int)

    def emp(level, mgr, region, dist, hire_lo, hire_hi):
        cnt[level] += 1
        code = f"{level}{cnt[level]:03d}" if level != "SM" else f"SM{cnt[level]:04d}"
        nm = _name(rng)
        e = dict(employee_code=code, employee_name=nm, level=level, manager_code=mgr, region=region, distributor_code=dist,
                 hire_date=date(rng.randint(hire_lo, hire_hi), rng.randint(1, 12), rng.randint(1, 28)).isoformat(), status="A",
                 email=f"{code.lower()}@dairy.example", last_updated="2025-12-31 00:00:00")
        u.employees.append(e)
        return code

    ss_index = defaultdict(int)
    for r in GEO:
        rsm = emp("RSM", "", r, "", 2012, 2018)
        for _ in range(3):
            asm = emp("ASM", rsm, r, "", 2014, 2020)
            for _ in range(3):
                dist = dists_by_region[r][ss_index[r] % 4]
                ss_index[r] += 1
                ss = emp("SS", asm, r, dist, 2016, 2022)
                for _ in range(4):
                    emp("SM", ss, r, dist, 2018, 2025)

    # outlets: 9-13 per SM
    u.outlets, u.visit_pattern = [], {}
    types, tw = list(OUTLET_TYPES), [OUTLET_TYPES[t][1] for t in OUTLET_TYPES]
    prov_geo = {p: (r, lat, lon, ds) for r, pl in GEO.items() for p, lat, lon, ds in pl}
    prov_by_region = {r: [p for p, *_ in pl] for r, pl in GEO.items()}
    for sm in [e for e in u.employees if e["level"] == "SM"]:
        for _ in range(rng.randint(9, 13)):
            n = len(u.outlets) + 1
            otype = rng.choices(types, tw)[0]
            channel, _, tierw = OUTLET_TYPES[otype]
            tier = rng.choices("ABC", tierw)[0]
            prov = rng.choice(prov_by_region[sm["region"]])
            _, lat, lon, ds = prov_geo[prov]
            dist = rng.choice(ds)
            code = f"OL{n:05d}"
            u.outlets.append(dict(outlet_code=code, outlet_name=f"{otype} {n}", outlet_type=otype, channel=channel, tier=tier,
                                  province=prov, district=dist, address=f"{rng.randint(1, 300)} Sample St, {dist}, {prov}",
                                  lat=round(lat + rng.gauss(0, 0.05), 6), lon=round(lon + rng.gauss(0, 0.05), 6),
                                  route_code=f"RT-{sm['employee_code']}", salesman_code=sm["employee_code"],
                                  distributor_code=sm["distributor_code"],
                                  open_date=date(rng.randint(2016, 2025), rng.randint(1, 12), rng.randint(1, 28)).isoformat(),
                                  status="I" if rng.random() < 0.04 else "A"))
            u.visit_pattern[code] = rng.choice({"A": [(0, 2, 4), (1, 3, 5)], "B": [(0, 3), (1, 4), (2, 5)],
                                                "C": [(0,), (1,), (2,), (3,), (4,), (5,)]}[tier])
    u.sku_by_cat = defaultdict(list)
    for p in u.products:
        u.sku_by_cat[p["category"]].append(p)
    u.product_by_sku = {p["sku"]: p for p in u.products}
    u.employee_by_code = {e["employee_code"]: e for e in u.employees}
    return u


def default_window(today=None):
    """History = first day of the month two months back .. today (3 months incl. the current partial month)."""
    today = today or datetime.now(ICT).date()     # Vietnam date, not the serverless UTC date
    y, m = today.year, today.month - 2
    if m < 1:
        y, m = y - 1, m + 12
    return date(y, m, 1), today


def _exec_p(tier):
    return {"A": 0.93, "B": 0.87, "C": 0.78}[tier]


def build_history(u, start, end):
    """Visits (plan + execution), order lines, stock snapshots, sales targets, monthly opex."""
    h = Universe()
    h.start, h.end = start, end
    days = [start + timedelta(i) for i in range((end - start).days + 1)]
    h.days = days
    cat_idx = {c: i for i, c in enumerate(CATEGORIES)}
    sku_cat_w = {t: [CAT_WEIGHTS[t][cat_idx[p["category"]]] for p in u.products] for t in CAT_WEIGHTS}
    outlets = sorted((o for o in u.outlets if o["status"] == "A"), key=lambda o: o["outlet_code"])

    h.visits, h.orders = [], []
    for d in days:
        if d.weekday() == 6:       # Sunday off
            continue
        r = _rng(u.seed, "day", d.isoformat())
        seq, oseq = defaultdict(int), 0
        for o in outlets:
            if d.weekday() not in u.visit_pattern[o["outlet_code"]]:
                continue
            sm = o["salesman_code"]
            seq[sm] += 1
            executed = r.random() < _exec_p(o["tier"])
            h.visits.append(dict(visit_date=d.isoformat(), salesman_code=sm, outlet_code=o["outlet_code"],
                                 route_code=o["route_code"], visit_seq=seq[sm], executed=executed))
            if not executed or r.random() > 0.72:
                continue
            oseq += 1
            oid = f"SO{d:%Y%m%d}{oseq:05d}"
            skus, picked = u.products, []
            for _ in range(r.randint(2, 5)):
                p = r.choices(skus, sku_cat_w[o["outlet_type"]])[0]
                if p["sku"] not in picked:
                    picked.append(p["sku"])
            pct = BASE_DISCOUNT[o["channel"]] + r.choice([0, 0, 0.01, 0.02])
            for ln, sku in enumerate(picked, 1):
                p = u.product_by_sku[sku]
                lo, hi = {"A": (2, 8), "B": (1, 5), "C": (1, 3)}[o["tier"]]
                cases = r.randint(lo, hi)
                if p["category"] == "Powdered Milk":
                    cases = min(cases, 2)
                units = cases * p["units_per_case"]
                gross = units * p["list_price"]
                disc = round(gross * pct)
                h.orders.append(dict(order_id=oid, line_no=ln, order_date=d.isoformat(), outlet_code=o["outlet_code"],
                                     salesman_code=sm, distributor_code=o["distributor_code"], sku=sku, qty_cases=cases,
                                     qty_units=units, unit_price=p["list_price"], gross_amount=gross, discount_amount=disc,
                                     net_amount=gross - disc))
    _stock(u, h)
    _targets_opex(u, h)
    return h


def _stock(u, h):
    days, n = h.days, len(h.days)
    idx = {d.isoformat(): i for i, d in enumerate(days)}
    rng = _rng(u.seed, "stock")
    dem = defaultdict(lambda: [0] * n)
    for o in h.orders:
        dem[(o["distributor_code"], o["sku"])][idx[o["order_date"]]] += o["qty_cases"]
    wh_of = {d["distributor_code"]: d["warehouse_code"] for d in u.distributors}
    region_of = {d["distributor_code"]: d["region"] for d in u.distributors}
    dc_of = {w["region"]: w["warehouse_code"] for w in u.warehouses if w["warehouse_type"] == "Regional DC"}
    dc_issue = defaultdict(lambda: [0] * n)
    h.stock = []

    def simulate(wh, p, arr, lot, cover_lo, cover_hi, push_to=None):
        avg = sum(arr) / n
        reorder = max(lot, math.ceil(avg * 5))
        target = max(2 * lot, math.ceil(avg * rng.uniform(cover_lo, cover_hi)))
        frac = rng.uniform(0, 0.08) if p["shelf_life_days"] <= 45 else rng.uniform(0, 0.02)
        closing_prev = target
        for i, d in enumerate(days):
            opening, issue = closing_prev, arr[i]
            level = opening - issue
            receipt = 0
            if level < 0 and rng.random() < 0.03:
                receipt = -level                              # rare stock-out: just enough to ship
            elif level < reorder and (level < 0 or rng.random() < 0.7):
                receipt = math.ceil((target - level) / lot) * lot
            closing = opening + receipt - issue
            h.stock.append(dict(snapshot_date=d.isoformat(), warehouse_code=wh, sku=p["sku"], opening_cases=opening,
                                receipt_cases=receipt, issue_cases=issue, closing_cases=closing,
                                near_expiry_cases=int(closing * frac * rng.random())))
            if push_to is not None:
                push_to[i] += receipt
            closing_prev = closing

    for dist in u.distributors:
        for p in u.products:
            arr = dem[(dist["distributor_code"], p["sku"])]
            simulate(wh_of[dist["distributor_code"]], p, arr, LOT_DIST, 8, 14,
                     dc_issue[(dc_of[region_of[dist["distributor_code"]]], p["sku"])])
    for region, dc in dc_of.items():
        for p in u.products:
            simulate(dc, p, dc_issue[(dc, p["sku"])], LOT_DC, 15, 25)


def _targets_opex(u, h):
    start, end = h.start, h.end
    months = sorted({d.strftime("%Y-%m") for d in h.days})
    region_of = {e["employee_code"]: e["region"] for e in u.employees}
    net_sm, net_region = defaultdict(float), defaultdict(float)
    for o in h.orders:
        ym = o["order_date"][:7]
        net_sm[(ym, o["salesman_code"])] += o["net_amount"]
        net_region[(ym, region_of[o["salesman_code"]])] += o["net_amount"]

    def frac(ym):
        y, m = int(ym[:4]), int(ym[5:])
        dim = calendar.monthrange(y, m)[1]
        lo, hi = max(start, date(y, m, 1)), min(end, date(y, m, dim))
        return ((hi - lo).days + 1) / dim

    h.month_frac = {ym: frac(ym) for ym in months}
    rt = _rng(u.seed, "target")
    h.targets = []
    for ym in months:
        for sm in [e for e in u.employees if e["level"] == "SM"]:
            actual = net_sm.get((ym, sm["employee_code"]), 0.0)
            full_month = actual / h.month_frac[ym]
            h.targets.append(dict(year_month=ym, salesman_code=sm["employee_code"],
                                  target_net_amount=int(round(full_month * rt.uniform(0.85, 1.15), -3))))
    ro = _rng(u.seed, "opex")
    heads = defaultdict(int)
    for e in u.employees:
        heads[e["region"]] += 1
    h.opex = []
    for ym in months:
        f = h.month_frac[ym]
        for region in GEO:
            rev = net_region.get((ym, region), 0.0)
            vals = {"6100": heads[region] * 10_000_000 * ro.uniform(0.97, 1.03) * f,
                    "6200": rev * ro.uniform(0.045, 0.055),
                    "6300": rev * ro.uniform(0.07, 0.09),
                    "6400": 200_000_000 * ro.uniform(0.95, 1.05) * f,
                    "6500": 120_000_000 * f,
                    "7100": rev * ro.uniform(0.002, 0.004),
                    "7200": 150_000_000 * ro.uniform(0.9, 1.1) * f}
            for acc, amt in vals.items():
                h.opex.append(dict(year_month=ym, region=region, account_code=acc, amount=int(round(amt, -3))))


def pick_update(u):
    """Deterministic 'business change' used by the update mode of every seeder (HR file + Postgres):
    one SM moves to another SS of the same distributor (new manager chain) and 6 outlets of a donor SM move to a
    receiver SM of the same distributor."""
    r = _rng(u.seed, "update")
    ss = [e for e in u.employees if e["level"] == "SS"]
    pairs = [(a, b) for a in ss for b in ss if a is not b and a["distributor_code"] == b["distributor_code"] and a["region"] == b["region"]]
    old_ss, new_ss = r.choice(pairs)
    sms = [e for e in u.employees if e["level"] == "SM" and e["manager_code"] == old_ss["employee_code"]]
    mover = r.choice(sms)
    same_dist = [e for e in u.employees if e["level"] == "SM" and e["distributor_code"] == mover["distributor_code"]
                 and e["employee_code"] != mover["employee_code"]]
    donor, receiver = r.sample(same_dist, 2)
    donor_outlets = sorted(o["outlet_code"] for o in u.outlets if o["salesman_code"] == donor["employee_code"] and o["status"] == "A")
    return dict(sm_code=mover["employee_code"], old_ss=old_ss["employee_code"], new_ss=new_ss["employee_code"],
                new_asm=new_ss["manager_code"], donor_sm=donor["employee_code"], receiver_sm=receiver["employee_code"],
                moved_outlets=donor_outlets[:6])


def checkin_events(u, h, since):
    """Kafka events for executed visits on/after `since` (about the last two days), plus ~10% duplicates."""
    outlet = {o["outlet_code"]: o for o in u.outlets}
    ev = []
    for v in h.visits:
        d = date.fromisoformat(v["visit_date"])
        if d < since or not v["executed"]:
            continue
        r = _rng(u.seed, "checkin", v["visit_date"], v["salesman_code"], v["outlet_code"])
        o = outlet[v["outlet_code"]]
        ts = datetime(d.year, d.month, d.day, 7, 30, tzinfo=ICT) + timedelta(minutes=v["visit_seq"] * 35 + r.randint(0, 10))
        ev.append(dict(event_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{v['visit_date']}:{v['salesman_code']}:{v['outlet_code']}")),
                       salesman_code=v["salesman_code"], outlet_code=v["outlet_code"],
                       event_ts=ts.isoformat(timespec="seconds"), visit_date=v["visit_date"],
                       lat=round(o["lat"] + r.gauss(0, 0.0004), 6), lon=round(o["lon"] + r.gauss(0, 0.0004), 6)))
    dup = _rng(u.seed, "dups", since.isoformat())
    ev += dup.sample(ev, max(1, len(ev) // 10)) if ev else []
    return ev


def file_feeds(u, h):
    """File-based source systems -> {landing_path: (columns, rows)}."""
    end = h.end

    def tab(rows, cols):
        return cols, [[r[c] for c in cols] for r in rows]

    cutoff = end - timedelta(days=2)
    plan = [dict(v, visited_flag=int(v["executed"] and date.fromisoformat(v["visit_date"]) <= cutoff)) for v in h.visits]
    stock_cols = ["snapshot_date", "warehouse_code", "sku", "opening_cases", "receipt_cases", "issue_cases", "closing_cases", "near_expiry_cases"]
    return {
        "hr/employee": tab(u.employees, ["employee_code", "employee_name", "level", "manager_code", "region", "distributor_code",
                                         "hire_date", "status", "email", "last_updated"]),
        "erp/material": tab(u.products, ["sku", "product_name", "category", "sub_category", "brand", "pack_type", "pack_size",
                                         "size_uom", "units_per_case", "shelf_life_days", "storage_type", "list_price",
                                         "std_cost", "barcode", "launch_date", "active_flag"]),
        "erp/account": (["account_code", "account_name", "account_group", "statement_section", "parent_code", "line_type", "sign", "sort_order"],
                        [list(a) for a in ACCOUNTS]),
        "erp/opex_monthly": tab(h.opex, ["year_month", "region", "account_code", "amount"]),
        "erp/sales_target": tab(h.targets, ["year_month", "salesman_code", "target_net_amount"]),
        "wms/warehouse": tab(u.warehouses, ["warehouse_code", "warehouse_name", "warehouse_type", "region", "province",
                                            "capacity_cases", "temperature_zone", "owner_distributor_code"]),
        "wms/stock_snapshot": tab(h.stock, stock_cols),
        "dms/distributor": tab(u.distributors, ["distributor_code", "distributor_name", "region", "province", "distributor_type",
                                                "contract_start", "credit_limit", "warehouse_code", "status"]),
        "dms/geography": tab(u.geography, ["region", "province", "district", "province_lat", "province_lon"]),
        "dms/visit_plan": tab(plan, ["visit_date", "salesman_code", "outlet_code", "route_code", "visit_seq", "visited_flag"]),
    }


OUTLET_COLS = ["outlet_code", "outlet_name", "outlet_type", "channel", "tier", "province", "district", "address", "lat", "lon",
               "route_code", "salesman_code", "distributor_code", "open_date", "status"]
ORDER_COLS = ["order_id", "line_no", "order_date", "outlet_code", "salesman_code", "distributor_code", "sku", "qty_cases",
              "qty_units", "unit_price", "gross_amount", "discount_amount", "net_amount"]
