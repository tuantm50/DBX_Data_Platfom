"""One function per check_id. Each returns dict(value, findings, note?) where value is a % (0-100), a count or an amount, or None
when the needed source is unavailable (status NOT_AVAILABLE). findings = [(object, layer, reason)].
Heuristic checks say so in the reason. All conventions come from the config (metadata/audit_config.json)."""
import re
from .connector import CLASS_TAGS, TABLE_TYPES, VIEW_TYPES, UNCLASSIFIED, category_from_tag

pct = lambda a, b: 100.0 if not b else 100.0 * a / b
PRIO = {"PHI": 0, "Confidential": 1, "PII": 2}
READ_PRIVS = {"SELECT", "ALL PRIVILEGES", "MODIFY"}


def load(con, now):
    """Read everything once; checks share it. `now` = current timestamp of the workspace (naive datetime)."""
    cfg = con.cfg
    ctx = {"con": con, "cfg": cfg, "now": now}
    for k, fn in (("tables_all", con.tables), ("columns_all", con.columns), ("ctags", con.column_tags), ("ttags", con.table_tags),
                  ("masks", con.column_masks), ("privs", con.privileges), ("reads", lambda: con.lineage_reads(cfg["unused_days"])),
                  ("lineage", con.lineage_any), ("batches", lambda: con.batches(cfg["batch_window_days"])), ("dq", con.dq_latest),
                  ("jobs", con.jobs), ("runs", lambda: con.job_runs(cfg["job_window_days"])),
                  ("cost", lambda: con.cost_usage(cfg["cost_window_days"])), ("clusters", con.clusters)):
        ctx[k], ctx[k + "_err"] = fn()
    allt = ctx["tables_all"] or []
    ctx["views"] = [t for t in allt if t["table_type"] in VIEW_TYPES]
    tbl_all = [t for t in allt if t["table_type"] in TABLE_TYPES]
    ctx["tables_inv"] = tbl_all                                   # every non-system table, any schema (inventory)
    ctx["tables"] = None if ctx["tables_all"] is None else [t for t in tbl_all if con.layer(t["schema_name"]) != UNCLASSIFIED]   # in layer scope
    ctx["tbl_set"] = {(t["schema_name"], t["table_name"]) for t in ctx["tables"] or []}
    ctx["tbl_inv_set"] = {(t["schema_name"], t["table_name"]) for t in tbl_all}
    ctx["tbl_tagnames"] = {}
    for t in ctx["ttags"] or []:
        ctx["tbl_tagnames"].setdefault((t["schema_name"], t["table_name"]), set()).add(t["tag_name"].lower())
    ctx["columns"] = None if ctx["columns_all"] is None else [c for c in ctx["columns_all"] if (c["schema_name"], c["table_name"]) in ctx["tbl_set"]]

    # sensitive columns: customer tags first; name heuristic only for columns that carry no classification tag
    tagged = {}
    for t in ctx["ctags"] or []:
        if t["tag_name"].lower() in CLASS_TAGS:
            key = (t["schema_name"], t["table_name"], t["column_name"])
            cat = category_from_tag(t["tag_name"], t.get("tag_value"))
            if key not in tagged or PRIO[cat] < PRIO[tagged[key]]:
                tagged[key] = cat
    masked = {(m["schema_name"], m["table_name"], m["column_name"]) for m in ctx["masks"] or []}
    sens = {}
    for key, cat in tagged.items():
        if (key[0], key[1]) in ctx["tbl_inv_set"]:
            sens[key] = (cat, "tag")
    for c in ctx["columns_all"] or []:
        key = (c["schema_name"], c["table_name"], c["column_name"])
        if key not in sens and (c["schema_name"], c["table_name"]) in ctx["tbl_inv_set"]:
            cat = con.detect(c["column_name"])
            if cat:
                sens[key] = (cat, "heuristic")
    ctx["sens"] = [dict(schema=k[0], table=k[1], column=k[2], category=v[0], source=v[1], layer=con.layer(k[0]),
                        tagged=k in tagged, masked=k in masked) for k, v in sorted(sens.items())]
    ctx["sens_scope"] = [s for s in ctx["sens"] if (s["schema"], s["table"]) in ctx["tbl_set"]]
    ctx["sens_tables"] = {(s["schema"], s["table"]) for s in ctx["sens"]}
    ctx["sens_schemas"] = {s["schema"] for s in ctx["sens"]}
    ctx["sizes"], ctx["sizes_err"] = con.sizes(tbl_all) if tbl_all else ({}, None)
    return ctx


def na(ctx, key):
    return {"value": None, "findings": [], "note": ctx.get(key + "_err")}


def lay(c, s):
    return c["con"].layer(s)


def sens_first(c, items, key):
    """Sort findings so tables that hold sensitive columns come first."""
    return sorted(items, key=lambda x: (0 if key(x) in c["sens_tables"] else 1, key(x)))


def human(b):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024 or u == "TB":
            return f"{b:.0f} {u}" if u == "B" else f"{b:.1f} {u}"
        b /= 1024


# ---------------------------------------------------------------- Governance
def _tbl_check(c, ok, reason, tagkey=None):
    t = c["tables"]
    if t is None: return na(c, "tables_all")
    bad = sens_first(c, [x for x in t if not ok(c, x)], lambda x: (x["schema_name"], x["table_name"]))
    return {"value": pct(len(t) - len(bad), len(t)), "total": len(t), "unit": "layer tables (brz/sil/gld)",
            "findings": [(f"{x['schema_name']}.{x['table_name']}", lay(c, x["schema_name"]), reason) for x in bad]}


has_owner = lambda c, x: bool((x["table_owner"] or "").strip())
has_steward = lambda c, x: "data_steward" in c["tbl_tagnames"].get((x["schema_name"], x["table_name"]), set())


def DG01(c): return _tbl_check(c, lambda c, x: has_owner(c, x) and has_steward(c, x), "No owner or no data_steward tag")
def DG02(c): return _tbl_check(c, lambda c, x: "data_classification" in c["tbl_tagnames"].get((x["schema_name"], x["table_name"]), set()), "No data_classification tag")
def DG03(c): return _tbl_check(c, has_owner, "No owner")
def DG04(c): return _tbl_check(c, has_steward, "No data_steward tag")


# ---------------------------------------------------------------- Security
def DS01(c):
    s = c["sens_scope"]
    bad = [x for x in s if not x["tagged"]]
    return {"value": pct(len(s) - len(bad), len(s)), "total": len(s), "unit": "sensitive columns in layer tables",
            "findings": [(f"{x['schema']}.{x['table']}.{x['column']}", x["layer"], f"Looks like {x['category']} (name heuristic) but has no classification tag") for x in bad]}


def DS02(c):
    p = c["privs"]
    if p is None: return na(c, "privs")
    allow = c["allow"]
    bad = [x for x in p if x["privilege"] in ("MODIFY", "ALL PRIVILEGES") and x["grantee"] not in allow and x["schema_name"] in c["con"].layers]
    return {"value": float(len(bad)), "findings": [(x["object"], lay(c, x["schema_name"]), f"{x['grantee']} has {x['privilege']} (direct write)") for x in bad]}


def DS03(c):
    if c["masks"] is None: return na(c, "masks")
    s = c["sens_scope"]
    bad = [x for x in s if not x["masked"]]
    return {"value": pct(len(s) - len(bad), len(s)), "total": len(s), "unit": "sensitive columns in layer tables", "findings": [(f"{x['schema']}.{x['table']}.{x['column']}", x["layer"], f"{x['category']} column without a column mask") for x in bad]}


def DS04(c):
    """Over-broad grants (definition in config): broad privileges at schema level, or broad read on a table with sensitive columns."""
    p = c["privs"]
    if p is None: return na(c, "privs")
    broad, wide = set(c["cfg"]["broad_privileges"]), {g.lower() for g in c["cfg"]["broad_read_grantees"]}
    bad = []
    for x in p:
        if x["grantee"] in c["allow"]: continue
        if x["level"] == "schema" and x["privilege"] in broad:
            bad.append((x["object"], lay(c, x["schema_name"]), f"{x['grantee']} has {x['privilege']} on the whole schema"))
        elif x["grantee"].lower() in wide and x["privilege"] in READ_PRIVS:
            sensitive = (x["schema_name"] in c["sens_schemas"]) if x["level"] == "schema" else (tuple(x["object"].split(".", 1)) in c["sens_tables"])
            if sensitive:
                bad.append((x["object"], lay(c, x["schema_name"]), f"{x['grantee']} has {x['privilege']} on sensitive data"))
    return {"value": float(len(bad)), "findings": bad}


def DS05(c):
    """Shared accounts: grantee names that match the config patterns, plus the list the customer confirmed."""
    p = c["privs"]
    if p is None: return na(c, "privs")
    pats = [re.compile(x, re.I) for x in c["cfg"]["shared_account_patterns"]]
    conf = {x.lower() for x in c["cfg"]["shared_account_confirmed"]}
    seen = {}
    for x in p:
        g = x["grantee"]
        if g.lower() in conf or any(r.search(g) for r in pats):
            seen.setdefault(g, []).append(x)
    f = [(g, "ALL", f"Shared-account name (convention/confirmed list); {len(v)} direct grants, e.g. {v[0]['privilege']} on {v[0]['object']}") for g, v in seen.items()]
    return {"value": float(len(seen)), "findings": f}


def DS06(c):
    """Machine accounts (service principals, matched by id pattern) with read on tables that hold sensitive columns."""
    p = c["privs"]
    if p is None: return na(c, "privs")
    mach = re.compile(c["cfg"]["machine_account_regex"], re.I)
    bad = []
    for x in p:
        if not mach.match(x["grantee"]) or x["privilege"] not in READ_PRIVS: continue
        hit = (x["schema_name"] in c["sens_schemas"]) if x["level"] == "schema" else (tuple(x["object"].split(".", 1)) in c["sens_tables"])
        if hit:
            bad.append((x["object"], lay(c, x["schema_name"]), f"Service principal {x['grantee']} has {x['privilege']} on sensitive data"))
    return {"value": float(len(bad)), "findings": bad}


def DS07(c):
    return {"value": None, "findings": [], "note": "AWS only: needs the AWS connector (IAM access-key age), not part of the Databricks phase"}


# ---------------------------------------------------------------- Metadata
def MM01(c):
    return _tbl_check(c, lambda c, x: bool((x["comment"] or "").strip()), "Table has no description")


def MM02(c):
    if c["columns"] is None: return na(c, "columns_all")
    cols = c["columns"]
    bad = [x for x in cols if not (x["comment"] or "").strip()]
    per = {}
    for x in bad: per[(x["schema_name"], x["table_name"])] = per.get((x["schema_name"], x["table_name"]), 0) + 1
    items = sens_first(c, list(per), lambda k: k)
    return {"value": pct(len(cols) - len(bad), len(cols)), "total": len(cols), "unit": "columns in layer tables", "findings": [(f"{s}.{t}", lay(c, s), f"{per[(s, t)]} columns without description") for s, t in items[:25]]}


def MM03(c):
    if c["lineage"] is None: return na(c, "lineage")
    have = {(x["schema_name"], x["table_name"]) for x in c["lineage"]}
    bad = sens_first(c, sorted(c["tbl_set"] - have), lambda k: k)
    return {"value": pct(len(c["tbl_set"]) - len(bad), len(c["tbl_set"])), "total": len(c["tbl_set"]), "unit": "layer tables", "findings": [(f"{s}.{t}", lay(c, s), "Lineage not recorded yet (lineage is only captured for tracked jobs)") for s, t in bad]}


# ---------------------------------------------------------------- Data quality
def DQ01(c):
    if c["dq"] is None: return na(c, "dq")
    text = " ".join(f"{r['CHECK_NAME']} {r['DETAIL'] or ''}".lower() for r in c["dq"])
    gold = sorted(t for s, t in c["tbl_set"] if lay(c, s) == "GLD")
    bad = [t for t in gold if t.lower() not in text and t.lower().replace("gld_", "") not in text]
    return {"value": pct(len(gold) - len(bad), len(gold)), "total": len(gold), "unit": "gold tables", "findings": [(f"gld.{t}", "GLD", "No DQ check mentions this table (name match heuristic; rules are read from etl.etl_dq_result)") for t in bad]}


def DQ02(c):
    d = c["dq"]
    if d is None or not d: return na(c, "dq")
    bad = [r for r in d if r["STATUS"] != "PASS"]
    return {"value": pct(len(d) - len(bad), len(d)), "total": len(d), "unit": "DQ rules", "findings": [(r["CHECK_NAME"], "GLD", f"{r['SEVERITY']} rule violated in the latest batch") for r in bad]}


def DQ03(c):
    d = c["dq"]
    if d is None or not d: return na(c, "dq")
    bad = [r for r in d if r["SEVERITY"] == "HARD" and r["STATUS"] == "FAIL"]
    return {"value": float(len(bad)), "findings": [(r["CHECK_NAME"], "GLD", "HARD check failed") for r in bad]}


def DQ04(c):
    """Freshness: last update of each table vs the expected cycle of its layer (config)."""
    if c["tables"] is None: return na(c, "tables_all")
    exp = c["cfg"]["freshness_hours"]
    rows = [x for x in c["tables"] if x["last_altered"] is not None]
    bad = []
    for x in rows:
        h = (c["now"] - x["last_altered"]).total_seconds() / 3600
        lim = exp.get(lay(c, x["schema_name"]))
        if lim and h > lim:
            bad.append((f"{x['schema_name']}.{x['table_name']}", lay(c, x["schema_name"]), f"Last updated {h:.0f}h ago, expected within {lim}h"))
    return {"value": pct(len(rows) - len(bad), len(rows)), "total": len(rows), "unit": "layer tables", "findings": bad}


# ---------------------------------------------------------------- Storage and operations
def OP01(c):
    b = c["batches"]
    if b is None or not b: return na(c, "batches")
    bad = [x for x in b if (x["JOBS_FAILED"] or 0) > 0 or "FAIL" in (x["BATCH_STATUS"] or "").upper()]
    return {"value": pct(len(b) - len(bad), len(b)), "total": len(b), "unit": "batches", "findings": [(x["BATCH_ID"], "ALL", f"Batch {x['BATCH_STATUS']}, {x['JOBS_FAILED']} jobs failed") for x in bad]}


def OP02(c):
    if c["reads"] is None: return na(c, "reads")
    read = {(x["schema_name"], x["table_name"]) for x in c["reads"]}
    bad = sorted(c["tbl_set"] - read, key=lambda k: -(c["sizes"] or {}).get(k, 0))
    sz = c["sizes"] or {}
    tot = sum(sz.get(k, 0) for k in bad)
    return {"value": float(len(bad)), "note": f"{human(tot)} in tables not read for {c['cfg']['unused_days']} days" if sz else None,
            "findings": [(f"{s}.{t}", lay(c, s), f"Not read in {c['cfg']['unused_days']} days" + (f", size {human(sz[(s, t)])}" if (s, t) in sz else "")) for s, t in bad]}


def OP03(c):
    """Job failure rate over the window. Running jobs are reported separately and left out of the denominator."""
    r = c["runs"]
    if r is None: return na(c, "runs")
    done = [x for x in r if x["outcome"] != "RUNNING"]
    failed = [x for x in done if x["outcome"] == "FAILED"]
    running = len(r) - len(done)
    per = {}
    for x in failed: per[x["job_name"]] = per.get(x["job_name"], 0) + 1
    return {"value": pct(len(done) - len(failed), len(done)), "total": len(done), "unit": "finished job runs", "note": f"{len(done)} finished runs in {c['cfg']['job_window_days']} days, {running} still running (not counted)" if done else "No finished runs in the window",
            "findings": [(j, "ALL", f"{n} failed runs in {c['cfg']['job_window_days']} days") for j, n in sorted(per.items(), key=lambda i: -i[1])]}


def OP04(c):
    """Idle-cluster proxy: all-purpose clusters with no/long auto-termination. Heuristic: system tables do not tell us the idle time directly."""
    cl = c["clusters"]
    if cl is None: return na(c, "clusters")
    lim = c["cfg"]["idle_cluster_max_autotermination_min"]
    bad = [x for x in cl if x["cluster_source"] in ("UI", "API") and (not x["auto_termination_minutes"] or x["auto_termination_minutes"] > lim)]
    return {"value": float(len(bad)), "findings": [(x["cluster_name"] or x["cluster_id"], "ALL", f"All-purpose cluster owned by {x['owned_by']}, auto-termination {x['auto_termination_minutes'] or 'off'} min (heuristic)") for x in bad]}


def OP05(c):
    """Cost per TB (info only). Cost = list price x usage from system.billing over the cost window; TB = size of the layer tables."""
    if c["cost"] is None: return na(c, "cost")
    total = sum(float(r["cost_usd"] or 0) for r in c["cost"])
    sz = sum((c["sizes"] or {}).get(k, 0) for k in c["tbl_set"])
    if not sz: return {"value": None, "findings": [], "note": c.get("sizes_err") or "No table size available"}
    tb = sz / 1024 ** 4
    return {"value": round(total / tb, 2), "findings": [], "note": f"USD {total:,.2f} list-price cost in {c['cfg']['cost_window_days']} days / {human(sz)} of layer tables"}


def OP06(c):
    """Share of cost that carries at least one custom tag (cost attribution)."""
    if c["cost"] is None: return na(c, "cost")
    total = sum(float(r["cost_usd"] or 0) for r in c["cost"])
    if not total: return {"value": None, "findings": [], "note": "No billed usage in the window"}
    untagged = {}
    for r in c["cost"]:
        if not r["tags"]:
            k = r["owner"]; untagged[k] = untagged.get(k, 0) + float(r["cost_usd"] or 0)
    tagged = total - sum(untagged.values())
    return {"value": 100.0 * tagged / total,
            "findings": [(k, "ALL", f"USD {v:,.2f} of untagged cost in {c['cfg']['cost_window_days']} days") for k, v in sorted(untagged.items(), key=lambda i: -i[1])[:15]]}


# ---------------------------------------------------------------- Integration
def IN01(c):
    b = c["batches"]
    if b is None or not b: return na(c, "batches")
    x = b[0]
    ok, bad = x["JOBS_SUCCESS"] or 0, x["JOBS_FAILED"] or 0
    return {"value": pct(ok, ok + bad), "total": ok + bad, "unit": "jobs", "findings": [(x["BATCH_ID"], "ALL", f"{bad} jobs failed in the latest batch")] if bad else []}


def IN02(c):
    j = c["jobs"]
    if j is None: return na(c, "jobs")
    brz = [x for x in j if x["LAYER"] in ("BRZ", "ING")]
    bad = [x for x in brz if not x["SRC_TYPE"]]
    return {"value": pct(len(brz) - len(bad), len(brz)), "total": len(brz), "unit": "bronze jobs", "findings": [(x["JOB_NAME"], "BRZ", "No source type defined") for x in bad]}


# ---------------------------------------------------------------- Architecture
def AR01(c):
    """Naming: tables and views in a layer schema must start with the schema prefix (config convention)."""
    if c["tables_all"] is None: return na(c, "tables_all")
    bad = [x for x in c["tables_all"] if x["schema_name"] in c["con"].layers and not x["table_name"].startswith(x["schema_name"] + "_")]
    return {"value": float(len(bad)), "findings": [(f"{x['schema_name']}.{x['table_name']}", lay(c, x["schema_name"]), "Name does not start with its layer prefix") for x in bad]}


def AR02(c):
    cols = c["columns"]
    if cols is None: return na(c, "columns_all")
    keys = {(x["schema_name"], x["table_name"]) for x in cols if x["column_name"].endswith("_key")}
    bad = sorted(t for s, t in c["tbl_set"] if lay(c, s) == "GLD" and t.startswith(("gld_d_", "gld_f_")) and ("gld", t) not in keys)
    return {"value": float(len(bad)), "findings": [(f"gld.{t}", "GLD", "Gold dim/fact without a *_key column") for t in bad]}


def AR03(c):
    """Duplicate structure: tables (>= 3 columns) in layer scope with exactly the same column names and types."""
    cols = c["columns"]
    if cols is None: return na(c, "columns_all")
    sig = {}
    for x in cols: sig.setdefault((x["schema_name"], x["table_name"]), []).append((x["column_name"], x["data_type"]))
    groups = {}
    for k, v in sig.items():
        if len(v) >= 3: groups.setdefault(tuple(sorted(v)), []).append(k)
    f = []
    for g in groups.values():
        if len(g) > 1:
            g = sorted(g)
            f += [(f"{s}.{t}", lay(c, s), f"Same structure as {g[0][0]}.{g[0][1]}") for s, t in g[1:]]
    return {"value": float(len(f)), "findings": f}


CHECKS = {f.__name__: f for f in (DG01, DG02, DG03, DG04, DS01, DS02, DS03, DS04, DS05, DS06, DS07, MM01, MM02, MM03, DQ01, DQ02, DQ03, DQ04,
                                  OP01, OP02, OP03, OP04, OP05, OP06, IN01, IN02, AR01, AR02, AR03)}
