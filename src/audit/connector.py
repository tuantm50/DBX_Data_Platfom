"""Databricks connector: the ONLY place that reads information_schema / system tables. Every read is metadata only (no
customer data; DESCRIBE DETAIL returns file statistics, not rows). A failed read returns (None, error) so checks can report
NOT_AVAILABLE instead of failing. A connector for another platform (Oracle, AWS) would implement the same methods.
All conventions (layers, excluded schemas, windows) come from the config dict (metadata/audit_config.json)."""
import re

UNCLASSIFIED = "UNCLASSIFIED"
TABLE_TYPES = ("MANAGED", "STREAMING_TABLE", "MANAGED_SHALLOW_CLONE", "EXTERNAL", "MATERIALIZED_VIEW")
VIEW_TYPES = ("VIEW",)
# column tag name -> default sensitivity category (tag value can refine it, see category_from_tag)
CLASS_TAGS = {"pii": "PII", "pii_type": "PII", "pii_direct": "PII", "phi": "PHI", "confidential": "Confidential",
              "sensitivity": None, "sensitivity_group": None, "data_classification": None}


def category_from_tag(name, value):
    cat = CLASS_TAGS.get(name.lower())
    if cat:
        return cat
    v = (value or "").lower()
    return "PHI" if "phi" in v or "health" in v else "Confidential" if "conf" in v or "restrict" in v else "PII"


def norm_category(c):
    c = (c or "").strip().lower()
    return "PHI" if c == "phi" else "Confidential" if c.startswith("conf") else "PII"


class DatabricksConnector:
    def __init__(self, spark, catalog, policy, config):
        self.spark, self.cat, self.policy, self.cfg = spark, catalog, policy, config   # policy = [(regex, category, severity)]
        self.IS = f"{catalog}.information_schema"
        self.layers = config["layers"]
        self.excl = ", ".join(f"'{s}'" for s in config["excluded_schemas"])
        self.in_scope = ", ".join(f"'{s}'" for s in self.layers)

    # ---- helpers -------------------------------------------------------------------------------------------------
    def _q(self, sql):
        try:
            return [r.asDict() for r in self.spark.sql(sql).collect()], None
        except Exception as e:
            return None, f"{type(e).__name__}: {str(e)[:120]}"

    def layer(self, schema):
        return self.layers.get(schema, UNCLASSIFIED)

    def detect(self, column):
        for p, cat, _ in self.policy:
            if re.search(p, column.lower()):
                return norm_category(cat)
        return None

    # ---- catalog and metadata ------------------------------------------------------------------------------------
    def tables(self):
        """ALL non-system tables and views (any schema). Layer is derived in Python from the config convention."""
        return self._q(f"SELECT table_schema AS schema_name, table_name, table_type, table_owner, comment, last_altered "
                       f"FROM {self.IS}.tables WHERE table_schema NOT IN ({self.excl})")

    def columns(self):
        return self._q(f"SELECT table_schema AS schema_name, table_name, column_name, data_type, comment FROM {self.IS}.columns "
                       f"WHERE table_schema NOT IN ({self.excl})")

    def column_tags(self):
        return self._q(f"SELECT schema_name, table_name, column_name, tag_name, tag_value FROM {self.IS}.column_tags WHERE schema_name NOT IN ({self.excl})")

    def table_tags(self):
        return self._q(f"SELECT schema_name, table_name, tag_name, tag_value FROM {self.IS}.table_tags WHERE schema_name NOT IN ({self.excl})")

    def column_masks(self):
        return self._q(f"SELECT table_schema AS schema_name, table_name, column_name FROM {self.IS}.column_masks WHERE table_schema NOT IN ({self.excl})")

    def sizes(self, tables, cap=400):
        """Table size in bytes via DESCRIBE DETAIL (file statistics only). Returns ({(schema, table): bytes}, error)."""
        out, err = {}, None
        for t in tables[:cap]:
            try:
                r = self.spark.sql(f"DESCRIBE DETAIL `{self.cat}`.`{t['schema_name']}`.`{t['table_name']}`").collect()
                out[(t["schema_name"], t["table_name"])] = int(r[0]["sizeInBytes"] or 0)
            except Exception as e:
                err = f"{type(e).__name__}: {str(e)[:100]}"
        return (out, None) if out or not tables else (None, err)

    # ---- access and security -------------------------------------------------------------------------------------
    def privileges(self):
        """All direct grants on tables and schemas (every non-system schema): list of dicts(schema_name, object, grantee, privilege, level)."""
        out, err, ok = [], None, False
        for sql in (
            f"SELECT table_schema AS schema_name, concat(table_schema,'.',table_name) AS object, grantee, privilege_type AS privilege, 'table' AS level "
            f"FROM {self.IS}.table_privileges WHERE table_schema NOT IN ({self.excl})",
            f"SELECT schema_name, schema_name AS object, grantee, privilege_type AS privilege, 'schema' AS level "
            f"FROM {self.IS}.schema_privileges WHERE schema_name NOT IN ({self.excl})",
        ):
            rows, e = self._q(sql)
            if rows is None:
                err = e
            else:
                ok, out = True, out + rows
        return (out, None) if ok else (None, err)

    def lineage_reads(self, days):
        """Tables read at least once in the last `days` (system.access.table_lineage)."""
        return self._q(f"SELECT DISTINCT source_table_schema AS schema_name, source_table_name AS table_name FROM system.access.table_lineage "
                       f"WHERE source_table_catalog = '{self.cat}' AND event_time >= current_timestamp() - INTERVAL {int(days)} DAYS")

    def lineage_any(self):
        return self._q(f"SELECT DISTINCT target_table_schema AS schema_name, target_table_name AS table_name FROM system.access.table_lineage "
                       f"WHERE target_table_catalog = '{self.cat}' UNION "
                       f"SELECT DISTINCT source_table_schema, source_table_name FROM system.access.table_lineage WHERE source_table_catalog = '{self.cat}'")

    # ---- pipelines and quality (etl control tables + lakeflow system tables) -------------------------------------
    def batches(self, days):
        return self._q(f"SELECT BATCH_ID, BATCH_STATUS, JOBS_SUCCESS, JOBS_FAILED, START_TS FROM {self.cat}.etl.etl_batch "
                       f"WHERE START_TS >= current_timestamp() - INTERVAL {int(days)} DAYS ORDER BY START_TS DESC")

    def dq_latest(self):
        return self._q(f"SELECT CHECK_NAME, SEVERITY, STATUS, DETAIL FROM {self.cat}.etl.etl_dq_result "
                       f"WHERE BATCH_ID = (SELECT BATCH_ID FROM {self.cat}.etl.etl_dq_result ORDER BY CREATED_DT DESC LIMIT 1)")

    def jobs(self):
        return self._q(f"SELECT LAYER, SRC_TYPE, SRC_PATH, SCRIPT, JOB_NAME FROM {self.cat}.etl.etl_job WHERE ACTIVE_FLG = 1")

    def job_runs(self, days):
        """Finished and running job runs in the window (system.lakeflow.job_run_timeline): one row per run."""
        return self._q(
            f"SELECT t.job_id, coalesce(j.name, cast(t.job_id AS string)) AS job_name, t.run_id, "
            f"max(t.result_state) AS result_state, max(t.period_end_time) AS end_ts, "
            f"CASE WHEN max(t.result_state) IS NULL THEN 'RUNNING' WHEN max(t.result_state) IN ('SUCCEEDED','SUCCESS') THEN 'SUCCESS' ELSE 'FAILED' END AS outcome "
            f"FROM system.lakeflow.job_run_timeline t "
            f"LEFT JOIN (SELECT job_id, max_by(name, change_time) AS name FROM system.lakeflow.jobs GROUP BY job_id) j ON j.job_id = t.job_id "
            f"WHERE t.period_start_time >= current_timestamp() - INTERVAL {int(days)} DAYS GROUP BY t.job_id, j.name, t.run_id")

    # ---- cost and compute ----------------------------------------------------------------------------------------
    def cost_usage(self, days):
        """List-price cost per day / owner / sku / tag set (system.billing.usage x list_prices). Metadata only."""
        return self._q(
            f"SELECT date(u.usage_date) AS usage_date, coalesce(u.identity_metadata.run_as, u.identity_metadata.owned_by, 'unknown') AS owner, "
            f"u.sku_name, u.custom_tags AS tags, u.usage_unit, sum(u.usage_quantity) AS quantity, "
            f"sum(u.usage_quantity * coalesce(p.pricing.default, 0)) AS cost_usd "
            f"FROM system.billing.usage u LEFT JOIN system.billing.list_prices p ON p.sku_name = u.sku_name AND u.usage_end_time >= p.price_start_time "
            f"AND (p.price_end_time IS NULL OR u.usage_end_time < p.price_end_time) "
            f"WHERE u.usage_date >= date_sub(current_date(), {int(days)}) GROUP BY 1, 2, 3, 4, 5")

    def clusters(self):
        """Latest state of each non-deleted cluster (system.compute.clusters)."""
        return self._q(
            "SELECT cluster_id, cluster_name, owned_by, cluster_source, auto_termination_minutes, change_time FROM ("
            "SELECT *, row_number() OVER (PARTITION BY cluster_id ORDER BY change_time DESC) AS rn FROM system.compute.clusters) "
            "WHERE rn = 1 AND delete_time IS NULL")
