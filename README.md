# DBX Data Platform - Dairy Sales & Distribution (sample)

A sample **medallion data platform (Bronze -> Silver -> Gold)** on Databricks, deployed as a **Databricks Asset Bundle**.
Business: a (fictional) Vietnamese company selling **milk goods** through distributors and salesmen. The ETL is **metadata-driven**
(a port of the Fabric "LightHouse" framework; the old Fabric notebooks stay in `ETL/` and `BRZ/` for reference only).
Tested on Databricks **Free Edition** (serverless only, catalog `workspace`).

---

## 1. Architecture

```
HRM files ─┐
ERP files ─┤                                          ┌── gld_d_*  dimensions (BI star schema)
WMS files ─┼─► landing ─► BRZ raw ─► SIL conformed ──►├── gld_f_*  facts
DMS files ─┤   Volume     (1:1)      (scd2/merge)     └── gld_a_*  BI aggregates
Holiday API┘                                               ▲
Aiven Postgres (outlet, sales_order)  --JDBC incremental----┤ (bronze append feed)
Aiven Kafka   (visit.checkin events)  --availableNow stream-┘
Control plane: <catalog>.etl.{etl_job, etl_log, etl_batch, etl_dq_result}
```

| Layer | Schema | What it holds |
|---|---|---|
| Landing | `landing` (Volumes `raw`, `system`) | Source files per `<system>/<table>/`, streaming checkpoints |
| Bronze | `brz` | Raw copy of every source (CSV columns kept as strings) |
| Silver | `sil` | Typed, trimmed, de-duplicated, conformed masters (SCD2 for employee and outlet) and facts |
| Gold | `gld` | Star schema for BI reports, plus pre-aggregated tables |
| Control | `etl` | Job config, run log, batch summary, data-quality results |

### One universe, many source systems
All data comes from one deterministic generator (`src/lighthouse/synth/universe.py`), so every code matches across systems:
- Every outlet belongs to a route owned by **one SM**; the SM sits in one chain **SM -> SS -> ASM -> RSM** inside the outlet's region and shares the outlet's **distributor**.
- Orders are taken by the outlet's SM on that SM's planned visit days; SKUs come from the product master.
- Stock **issues** of a distributor warehouse per day = sales cases of that distributor that day; receipts replenish from the regional DC; `closing = opening + receipts - issues`.
- **P&L revenue and COGS are computed from the sales fact**; only opex/other income come from the ERP feed. Targets are per SM per month.
- Kafka check-ins are generated from the real planned visits (about 85% executed, about 10% duplicated).
Scale: 3 regions, 3 RSM, 9 ASM, 27 SS, 108 SM, 12 distributors, 15 warehouses (3 regional DC + 12 distributor), about 1,170 outlets, 39 SKUs, about 3 months of history (first day of the month two months back until today).

### Source systems
| System | Feed | Where | Bronze table |
|---|---|---|---|
| HRM | Employees (RSM/ASM/SS/SM, manager, status) + change files | `landing/raw/hr/employee` | `brz_hr_employee` |
| ERP | Product master, chart of accounts, monthly opex by region, monthly sales target by SM | `erp/*` | `brz_erp_*` |
| WMS | Warehouses, daily stock snapshot (warehouse x SKU) | `wms/*` | `brz_wms_*` |
| DMS (files) | Distributors, geography, visit plan | `dms/*` | `brz_dms_*` |
| DMS (Postgres) | `outlet`, `sales_order` lines (incremental on `updated_at`) | Aiven Postgres | `brz_pg_outlet`, `brz_pg_sales_order` |
| Field app (Kafka) | `visit.checkin` events | Aiven Kafka | `brz_kafka_visit_checkin` |
| Holiday API | Vietnam public holidays (Nager API + `holidays` package for lunar holidays) | `api/holiday` | `brz_api_holiday` |

---

## 2. Gold star schema (for BI)

```
                        gld_d_date ─────────────┐
 gld_d_geography ─┐                              │
 gld_d_channel ───┼─► gld_d_outlet (SCD2) ──┐    │
 gld_d_distributor┘        │                 ├─► gld_f_sales ◄── gld_d_product
        ▲                  ▼                 │      (order line)
 gld_d_warehouse    gld_d_sales_hierarchy ───┼─► gld_f_visit (planned vs checked-in)
        ▲            (SM>SS>ASM>RSM)         ├─► gld_f_sales_target
        │                  ▲                 │
 gld_f_stock_snapshot      └ gld_d_employee (SCD2, all levels)
 (warehouse x SKU x day)
                       gld_f_pnl_monthly (month x region x account) ◄── gld_d_account
 Aggregates: gld_a_sales_achievement · gld_a_stock_cover · gld_a_pnl_summary
```

| Table | Grain | Notes |
|---|---|---|
| `gld_d_date` | day, 1999-2027 | day/week/month/quarter/year attributes, ISO week, `is_weekend`, `is_holiday`, `holiday_name`, `is_working_day` |
| `gld_d_product` | SKU | category > sub_category > brand > sku, pack, `units_per_case`, shelf life, storage, list price, std cost, `std_margin_pct` |
| `gld_d_employee` | employee version | all levels, `manager_key`, region, hire date, tenure, SCD2 `valid_from/valid_to/is_current` |
| `gld_d_sales_hierarchy` | SM | flattened SM/SS/ASM/RSM codes and names, region, distributor, `hierarchy_path`; use for slicers and row-level security (current org, Type 1) |
| `gld_d_outlet` | outlet version (SCD2) | type, channel, tier, province, district, geography, lat/lon, route, assigned SM, distributor, open date |
| `gld_d_distributor`, `gld_d_warehouse`, `gld_d_geography`, `gld_d_channel`, `gld_d_account` | | small conformed dimensions; every dim has an `Unspecified` member (`key = -1`) |
| `gld_f_sales` | order line | qty cases/units, gross, discount, net, COGS, gross margin; outlet joined **as of the order date** |
| `gld_f_visit` | planned visit | planned / check-in / executed flags, first check-in time, working-day flag |
| `gld_f_stock_snapshot` | warehouse x SKU x day | opening, receipts, issues, closing (cases, units, value), near-expiry, stock-out flag, days of cover |
| `gld_f_sales_target` | SM x month | net revenue target |
| `gld_f_pnl_monthly` | month x region x account | long format with subtotals; revenue +, costs -, tax 20% |
| `gld_a_*` | | sales achievement (actual vs target by SM with full hierarchy), latest stock cover, P&L summary with margins |

### Data-quality gate (`src/quality/dq_checks.py`, results in `etl.etl_dq_result`)
HARD rules fail the job: no fact row with an unspecified or missing dimension key; keys unique; one current version per outlet/employee;
every SM has SS, ASM and RSM of the same region; `gross - discount = net`; stock identity; **P&L net revenue = sum of sales net per month and region**;
P&L leaf lines sum to net income. SOFT rules only report: stock issues vs sales, achievement plausibility.

---

## 3. How the ETL framework works

```
Lakeflow Job dp_daily_etl:  ingest_api -> bronze -> silver -> gold -> dq_checks -> end_batch
orch_master.py (LAYER=BRZ|SIL|GLD)
   1. read active jobs of the layer from etl.etl_job
   2. group them into dependency levels (DEPENDENCY_JOB = pipe-separated JOB_NAMEs of the same layer)
   3. run each level in parallel with a thread pool, IN-PROCESS (lighthouse/job_runner.py)
   4. stop before the next level when a job failed
job_runner.run_job (one etl_job row)
   read source: file (CSV/JSON from the Volume) | sql (src/sql/<SCRIPT>) | jdbc (Aiven Postgres incremental)
   -> duplicate check (CHECK_DUP) -> Writer.write(LOAD_TYPE) -> update LAST_EXTRACT_DATE -> etl_log rows
```
**Batch ID** = the Lakeflow job run id (`{{job.run_id}}`); it is written to every log row and to `ETL_BATCH_ID` of every target row.

Load types (`src/lighthouse/data_ops.py`): `overwrite`, `append`, `merge` (needs `INTEGRATION_KEY`), `period`, `scd2`
(`INTEGRATION_KEY` + `SCD2_COLUMN`; the first version of a key starts at 1900-01-01 so as-of joins also match historical facts).
Postgres incremental: `DATE_COLUMN > LAST_EXTRACT_DATE - 10 min` (Asia/Saigon); bronze is append-only, silver keeps the latest row per key.
Kafka: `src/ingest/ingest_kafka.py` consumes with `Trigger.AvailableNow` and a checkpoint in the Volume; silver keeps only check-ins that match a planned visit and de-duplicates by `event_id`.

---

## 4. Repository layout

```
databricks.yml                bundle: variables (catalog, batch_group), target dev
resources/schemas.yml         UC schemas landing/brz/sil/gld/etl + Volumes raw/system
resources/jobs.yml            job_setup, job_daily_etl, job_pg_demo, job_hr_change, job_kafka_checkin
metadata/etl_job.csv          46 jobs (14 bronze/ingest, 14 silver, 18 gold): the single source of truth for the pipeline
src/lighthouse/               framework: controller, data_ops (writers), job_runner, kafka_utils, synth/universe (data generator)
src/orchestrator/             orch_master (layer runner), end_batch (batch summary)
src/runner/run_job.py         run ONE etl_job row manually
src/setup/                    init_tables, load_metadata (full sync), generate_sample_data, seed_postgres, simulate_checkins
src/ingest/                   ingest_holidays_api, ingest_kafka
src/quality/dq_checks.py      data-quality gate
src/sql/                      silver and gold transformations (@CATALOG placeholder)
src/audit/                    data audit: connector (metadata reads), checks, scoring, run_audit notebook
src/quality/                  also tag_report + governance_report (feed the governance dashboard)
metadata/audit_checklist.csv  29 audit checks (weight, severity, target); audit_config.json = customer conventions
app/                          Streamlit Databricks App "dp-data-audit" (reads etl.audit_* only)
dashboards/                   Lakeview dashboards (sales control tower, governance admin)
_ETL/ _BRZ/                   legacy Fabric notebooks (reference only)
```

---

## 5. Deploy and run

Prerequisites: Databricks CLI, a profile (`databricks auth login --host <workspace-url>`), and an Aiven Postgres + Kafka service
with these secrets in scope `aiven`: `pg_host pg_port pg_user pg_password pg_db kafka_bootstrap kafka_user kafka_password kafka_ca_pem`.

```powershell
databricks bundle validate -p <profile>
databricks bundle deploy   -p <profile>
databricks bundle run job_setup        -p <profile>                 # control tables, file feeds, holidays, etl_job
databricks bundle run job_pg_demo      -p <profile> --params MODE=seed   # Postgres outlet + sales_order
databricks bundle run job_kafka_checkin -p <profile>                # produce + consume check-ins
databricks bundle run job_daily_etl    -p <profile>                 # bronze -> silver -> gold -> dq -> batch summary
```
Rerun `job_setup` and `job_pg_demo MODE=seed` together when you want a fresh universe (history is deterministic per date).

**Business-change demo (SCD2):** `job_hr_change` (one SM moves to another SS of the same distributor) and
`job_pg_demo --params MODE=update` (6 outlets move to another SM, 10 order lines corrected, new orders from the new SM), then `job_daily_etl`.
Check: `gld_d_employee` has two versions of the moved SM, `gld_d_sales_hierarchy` shows the new SS/ASM, `gld_d_outlet` has new versions
and `gld_f_sales` attributes old orders to the old version and new orders to the new one.

### Check results
```sql
SELECT * FROM workspace.etl.etl_batch ORDER BY START_TS DESC;
SELECT * FROM workspace.etl.etl_dq_result WHERE STATUS = 'FAIL';
SELECT * FROM workspace.gld.gld_a_pnl_summary ORDER BY year_month, region;
```

## 6. Data audit and audit app

A metadata-only audit of the platform, built to be attached to a customer workspace. It never reads customer data: only `information_schema`,
`system.access / billing / compute / lakeflow` and the `etl.*` control tables (`DESCRIBE DETAIL` is used for table size: file statistics only).
Requirements: `docs/REQUIREMENT_DASHBOAR_AUDIT_RESULT.pdf` (5 outputs); concept: `docs/Data_Platform_Audit_Proposal_v3 2.pdf`.

```
job dp_audit (daily 07:30 Asia/Saigon) -> src/audit/run_audit.py
   metadata/audit_config.json   customer conventions: layers, excluded schemas, windows, freshness, grant/shared-account rules
   connector.py   the only place that reads the platform (a failed read = NOT_AVAILABLE, not an error)
   checks.py      one function per check_id in metadata/audit_checklist.csv (29 checks)
   scoring.py     check score 0-10 -> weighted group score -> overall = mean of the 7 group scores (INFO checks are not scored)
   writes (append, keyed by run_id = history): etl.audit_run, audit_check_result, audit_group_score, audit_finding,
                                               audit_inventory, audit_sensitive_column, audit_cost
app/ (Streamlit, Databricks App dp-data-audit) -> reads those tables through a SQL warehouse
```

| App page | Requirement output | Content |
|---|---|---|
| Overall | overview | overall + 7 area scores (click a card to open its page), explanation of the scoring, change vs previous run, weakest area, **what to focus on**, score trend, all checks |
| Governance | Output 1 | tables and views counted separately, columns per layer (`UNCLASSIFIED` for non-matching schemas), PII/PHI/Confidential split with source `tag` vs `heuristic`, tagging checks, run-vs-run history |
| Security | Output 2 | data protection (% masked) and access (direct write, over-broad grants, shared accounts, machine accounts reading sensitive tables, AWS key age) |
| Metadata | Output 3 | descriptions, owner / steward / both, lineage, **by layer**, missing tables with sensitive ones first |
| Quality & Architecture | Output 4 | DQ coverage and violations (read from `etl_dq_result`), freshness vs expected cycle, naming, missing keys, duplicate structure |
| Cost & Storage | Output 5 | cost per TB, cost by owner/machine account and by tag, unread tables with size, idle-cluster candidates, job and batch success (running jobs excluded) |
| Backlog | | findings by severity/group/layer with CSV export |

Every section page ends with "How each check is scored" (rule, weight, severity) and one findings table with a filter. `app/app.py` is only the page router.
**Scoring (0-10):** `pct` checks score `10 * value / target` (capped at 10); `count` checks score 10 at 0 and 0 at `target` or more; `info` is shown only.
PASS >= 8, WARN >= 5, else FAIL. Runs stored before the change are on 0-5; the app scales them to 0-10. `NOT_AVAILABLE` (source unreadable) and `INFO` are left out of the averages.
Heuristic results say so: sensitive columns without a tag are guessed from the column name (`metadata/sensitivity_policy.csv`); idle clusters are a proxy
(all-purpose cluster with no or long auto-termination); lineage is reported as "not recorded yet", never "no lineage".

**Deploy and run:**
```powershell
databricks bundle deploy -p <profile>                              # also deploys the app (resources/apps.yml)
databricks bundle run job_audit_demo_flaws -p <profile>            # demo: plant weak points (ACTION=CLEAN removes them)
databricks bundle run job_demo_failing -p <profile>                # demo: a job that fails, run it 2-3 times
databricks bundle run job_audit -p <profile>                       # audit run; optional --params WRITE_ALLOWLIST=<principals allowed to write>
```
Grants for the customer workspace: the audit job identity needs `BROWSE`/`USE` on the catalog and `SELECT` on `system.*`
(`access`, `billing`, `compute`, `lakeflow`) and no table SELECT. The app's service principal needs `USE CATALOG`, `USE SCHEMA` and `SELECT` on `workspace.etl`
(the SQL warehouse permission is set by the bundle; `warehouse_id` is a bundle variable).
Add a check = a function in `checks.py` plus a row in `audit_checklist.csv`; change a convention = edit `audit_config.json`.

**Not in the Databricks phase:** Oracle and AWS connectors (AWS access-key rotation DS07 shows NOT_AVAILABLE), cost by tag key breakdown beyond tagged/untagged,
and the proposal's pipeline-level checks (pipelines with tests/retry, direct edits on prod from `system.access.audit`).

## 7. How to extend
Add a table = add a SQL file in `src/sql/` (or a file/JDBC source) and a row in `metadata/etl_job.csv`, deploy, run the `load_metadata` task
of `job_setup` (it fully syncs `etl_job`: rows removed from the CSV are deleted). Gold tables should reuse the conformed dimension keys and be added to `dq_checks.py`.

## 8. Known limits
- Free Edition: serverless only, no email alerts, single `dev` target. Surrogate keys are `ROW_NUMBER` per rebuild, so refresh the BI model fully after each load.
- `gld_d_sales_hierarchy` is Type 1 (re-orgs restate the hierarchy); history of who reported to whom is in `gld_d_employee`.
- All business data (products, brands, prices, opex, targets) is synthetic and not calibrated to a real company.
