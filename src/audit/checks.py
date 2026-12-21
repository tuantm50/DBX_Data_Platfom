"""One function per check_id. Each returns dict(value, findings) where value is a % (0-100) or a count, or None when the
needed source is unavailable (status NOT_AVAILABLE). findings = [(object, layer, reason)]. Heuristic checks say so in the reason."""
from .connector import LAYERS, CLASS_TAGS

L = lambda s: LAYERS.get(s, s.upper())
pct = lambda a, b: 100.0 if not b else 100.0 * a / b


def load(con):
    """Read everything once; checks share it."""
    ctx = {"con": con}
    for k, fn in (("tables", con.tables), ("columns", con.columns), ("ctags", con.column_tags), ("ttags", con.table_tags),
                  ("masks", con.column_masks), ("privs", con.privileges), ("reads", con.lineage_reads), ("lineage", con.lineage_any),
                  ("batches", con.batches), ("dq", con.dq_latest), ("jobs", con.jobs)):
        ctx[k], ctx[k + "_err"] = fn()
    ctx["tbl_set"] = {(t["schema_name"], t["table_name"]) for t in ctx["tables"] or []}
    ctx["tbl_tagnames"] = {}
    for t in ctx["ttags"] or []:
        ctx["tbl_tagnames"].setdefault((t["schema_name"], t["table_name"]), set()).add(t["tag_name"].lower())
    ctx["col_class"] = {(t["schema_name"], t["table_name"], t["column_name"]) for t in ctx["ctags"] or [] if t["tag_name"].lower() in CLASS_TAGS}
    ctx["sens_cols"] = [(c["schema_name"], c["table_name"], c["column_name"], con.detect(c["column_name"]))
                        for c in ctx["columns"] or [] if (c["schema_name"], c["table_name"]) in ctx["tbl_set"] and con.detect(c["column_name"])]
    return ctx


def na(ctx, key):
    return {"value": None, "findings": [], "note": ctx.get(key + "_err")}


def DG01(c):
    t = c["tables"]
    if t is None: return na(c, "tables")
    bad = [x for x in t if not (x["table_owner"] and "data_steward" in c["tbl_tagnames"].get((x["schema_name"], x["table_name"]), set()))]
    return {"value": pct(len(t) - len(bad), len(t)), "findings": [(f"{x['schema_name']}.{x['table_name']}", L(x["schema_name"]), "No owner or no data_steward tag") for x in bad]}


def DG02(c):
    t = c["tables"]
    if t is None: return na(c, "tables")
    bad = [x for x in t if "data_classification" not in c["tbl_tagnames"].get((x["schema_name"], x["table_name"]), set())]
    return {"value": pct(len(t) - len(bad), len(t)), "findings": [(f"{x['schema_name']}.{x['table_name']}", L(x["schema_name"]), "No data_classification tag") for x in bad]}


def DS01(c):
    s = c["sens_cols"]
    bad = [x for x in s if (x[0], x[1], x[2]) not in c["col_class"]]
    return {"value": pct(len(s) - len(bad), len(s)),
            "findings": [(f"{a}.{b}.{col}", L(a), f"Looks like {cat} (name heuristic) but has no classification tag") for a, b, col, cat in bad]}


def DS02(c):
    p = c["privs"]
    if p is None: return na(c, "privs")
    allow = c.get("allow", set())
    bad = [x for x in p if x["grantee"] not in allow]
    return {"value": float(len(bad)), "findings": [(x["object"], L(x["schema_name"]), f"{x['grantee']} has {x['privilege']}") for x in bad]}


def DS03(c):
    if c["masks"] is None: return na(c, "masks")
    masked = {(m["schema_name"], m["table_name"], m["column_name"]) for m in c["masks"]}
    s = c["sens_cols"]
    bad = [x for x in s if (x[0], x[1], x[2]) not in masked]
    return {"value": pct(len(s) - len(bad), len(s)), "findings": [(f"{a}.{b}.{col}", L(a), f"{cat} column without a column mask") for a, b, col, cat in bad]}


def MM01(c):
    t = c["tables"]
    if t is None: return na(c, "tables")
    bad = [x for x in t if not (x["comment"] or "").strip()]
    return {"value": pct(len(t) - len(bad), len(t)), "findings": [(f"{x['schema_name']}.{x['table_name']}", L(x["schema_name"]), "Table has no description") for x in bad]}


def MM02(c):
    cols = [x for x in c["columns"] or [] if (x["schema_name"], x["table_name"]) in c["tbl_set"]]
    if c["columns"] is None: return na(c, "columns")
    bad = [x for x in cols if not (x["comment"] or "").strip()]
    per = {}
    for x in bad: per[(x["schema_name"], x["table_name"])] = per.get((x["schema_name"], x["table_name"]), 0) + 1
    return {"value": pct(len(cols) - len(bad), len(cols)), "findings": [(f"{s}.{t}", L(s), f"{n} columns without description") for (s, t), n in sorted(per.items(), key=lambda i: -i[1])[:25]]}


def MM03(c):
    if c["lineage"] is None: return na(c, "lineage")
    have = {(x["schema_name"], x["table_name"]) for x in c["lineage"]}
    bad = sorted(c["tbl_set"] - have)
    return {"value": pct(len(c["tbl_set"]) - len(bad), len(c["tbl_set"])), "findings": [(f"{s}.{t}", L(s), "No lineage recorded yet (tracking may have started recently)") for s, t in bad]}


def DQ01(c):
    if c["dq"] is None: return na(c, "dq")
    text = " ".join(f"{r['CHECK_NAME']} {r['DETAIL'] or ''}".lower() for r in c["dq"])
    gold = sorted(t for s, t in c["tbl_set"] if s == "gld")
    bad = [t for t in gold if t.lower() not in text and t.lower().replace("gld_", "") not in text]
    return {"value": pct(len(gold) - len(bad), len(gold)), "findings": [(f"gld.{t}", "GLD", "No DQ check mentions this table (name match heuristic)") for t in bad]}


def DQ02(c):
    d = c["dq"]
    if d is None or not d: return na(c, "dq")
    bad = [r for r in d if r["STATUS"] != "PASS"]
    return {"value": pct(len(d) - len(bad), len(d)), "findings": [(r["CHECK_NAME"], "GLD", f"{r['SEVERITY']} check failed") for r in bad]}


def DQ03(c):
    d = c["dq"]
    if d is None or not d: return na(c, "dq")
    bad = [r for r in d if r["SEVERITY"] == "HARD" and r["STATUS"] == "FAIL"]
    return {"value": float(len(bad)), "findings": [(r["CHECK_NAME"], "GLD", "HARD check failed") for r in bad]}


def OP01(c):
    b = c["batches"]
    if b is None or not b: return na(c, "batches")
    bad = [x for x in b if (x["JOBS_FAILED"] or 0) > 0 or "FAIL" in (x["BATCH_STATUS"] or "").upper()]
    return {"value": pct(len(b) - len(bad), len(b)), "findings": [(x["BATCH_ID"], "ALL", f"Batch {x['BATCH_STATUS']}, {x['JOBS_FAILED']} jobs failed") for x in bad]}


def OP02(c):
    if c["reads"] is None: return na(c, "reads")
    read = {(x["schema_name"], x["table_name"]) for x in c["reads"]}
    bad = sorted(c["tbl_set"] - read)
    return {"value": float(len(bad)), "findings": [(f"{s}.{t}", L(s), "Not read in the last 90 days") for s, t in bad]}


def IN01(c):
    b = c["batches"]
    if b is None or not b: return na(c, "batches")
    x = b[0]
    ok, bad = x["JOBS_SUCCESS"] or 0, x["JOBS_FAILED"] or 0
    return {"value": pct(ok, ok + bad), "findings": [(x["BATCH_ID"], "ALL", f"{bad} jobs failed in the latest batch")] if bad else []}


def IN02(c):
    j = c["jobs"]
    if j is None: return na(c, "jobs")
    brz = [x for x in j if x["LAYER"] in ("BRZ", "ING")]
    bad = [x for x in brz if not x["SRC_TYPE"]]
    return {"value": pct(len(brz) - len(bad), len(brz)), "findings": [(x["JOB_NAME"], "BRZ", "No source type defined") for x in bad]}


def AR01(c):
    a, err = c["con"].all_schema_tables()
    if a is None: return {"value": None, "findings": [], "note": err}
    bad = [x for x in a if x["schema_name"] in LAYERS and not x["table_name"].startswith(x["schema_name"] + "_")]
    return {"value": float(len(bad)), "findings": [(f"{x['schema_name']}.{x['table_name']}", L(x["schema_name"]), "Table name does not start with its layer prefix") for x in bad]}


def AR02(c):
    cols = c["columns"]
    if cols is None: return na(c, "columns")
    keys = {(x["schema_name"], x["table_name"]) for x in cols if x["column_name"].endswith("_key")}
    bad = sorted(t for s, t in c["tbl_set"] if s == "gld" and t.startswith(("gld_d_", "gld_f_")) and ("gld", t) not in keys)
    return {"value": float(len(bad)), "findings": [(f"gld.{t}", "GLD", "Gold dim/fact without a *_key column") for t in bad]}


CHECKS = {f.__name__: f for f in (DG01, DG02, DS01, DS02, DS03, MM01, MM02, MM03, DQ01, DQ02, DQ03, OP01, OP02, IN01, IN02, AR01, AR02)}
