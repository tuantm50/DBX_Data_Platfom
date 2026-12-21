"""Databricks connector: the ONLY place that reads information_schema / system tables. Every read is metadata only (no
customer data). A failed read returns (None, error) so checks can report NOT_AVAILABLE instead of failing.
A connector for another platform (Oracle, AWS) would implement the same methods."""
import re

LAYERS = {"brz": "BRZ", "sil": "SIL", "gld": "GLD"}
CLASS_TAGS = {"pii", "pii_type", "pii_direct", "phi", "confidential", "sensitivity", "sensitivity_group", "data_classification"}
TABLE_TYPES = "('MANAGED','STREAMING_TABLE','MANAGED_SHALLOW_CLONE','EXTERNAL')"


class DatabricksConnector:
    def __init__(self, spark, catalog, policy):
        self.spark, self.cat, self.policy = spark, catalog, policy   # policy = [(regex, category, severity)]
        self.IS = f"{catalog}.information_schema"
        self.ls = ", ".join(f"'{s}'" for s in LAYERS)

    def _q(self, sql):
        try:
            return [r.asDict() for r in self.spark.sql(sql).collect()], None
        except Exception as e:
            return None, f"{type(e).__name__}: {str(e)[:120]}"

    def detect(self, column):
        for p, cat, _ in self.policy:
            if re.search(p, column.lower()):
                return cat
        return None

    def tables(self):
        return self._q(f"SELECT table_schema AS schema_name, table_name, table_owner, comment FROM {self.IS}.tables "
                       f"WHERE table_schema IN ({self.ls}) AND table_type IN {TABLE_TYPES}")

    def columns(self):
        return self._q(f"SELECT table_schema AS schema_name, table_name, column_name, comment FROM {self.IS}.columns WHERE table_schema IN ({self.ls})")

    def column_tags(self):
        return self._q(f"SELECT schema_name, table_name, column_name, tag_name FROM {self.IS}.column_tags WHERE schema_name IN ({self.ls})")

    def table_tags(self):
        return self._q(f"SELECT schema_name, table_name, tag_name FROM {self.IS}.table_tags WHERE schema_name IN ({self.ls})")

    def column_masks(self):
        return self._q(f"SELECT table_schema AS schema_name, table_name, column_name FROM {self.IS}.column_masks WHERE table_schema IN ({self.ls})")

    def privileges(self):
        """Direct write grants on layer schemas/tables: list of dicts(schema_name, object, grantee, privilege)."""
        out, err = [], None
        for sql in (
            f"SELECT table_schema AS schema_name, concat(table_schema,'.',table_name) AS object, grantee, privilege_type AS privilege FROM {self.IS}.table_privileges WHERE table_schema IN ({self.ls})",
            f"SELECT schema_name, schema_name AS object, grantee, privilege_type AS privilege FROM {self.IS}.schema_privileges WHERE schema_name IN ({self.ls})",
        ):
            rows, e = self._q(sql)
            if rows is None:
                err = e
            else:
                out += [r for r in rows if r["privilege"] in ("MODIFY", "ALL PRIVILEGES")]
        return (out, None) if out or not err else (None, err)

    def lineage_reads(self, days=90):
        """Tables read at least once in the last `days` (system.access.table_lineage)."""
        rows, err = self._q(f"SELECT DISTINCT source_table_schema AS schema_name, source_table_name AS table_name FROM system.access.table_lineage "
                            f"WHERE source_table_catalog = '{self.cat}' AND event_time >= current_timestamp() - INTERVAL {days} DAYS")
        return rows, err

    def lineage_any(self):
        rows, err = self._q(f"SELECT DISTINCT target_table_schema AS schema_name, target_table_name AS table_name FROM system.access.table_lineage "
                            f"WHERE target_table_catalog = '{self.cat}' UNION "
                            f"SELECT DISTINCT source_table_schema, source_table_name FROM system.access.table_lineage WHERE source_table_catalog = '{self.cat}'")
        return rows, err

    def batches(self, days=30):
        return self._q(f"SELECT BATCH_ID, BATCH_STATUS, JOBS_SUCCESS, JOBS_FAILED, START_TS FROM {self.cat}.etl.etl_batch "
                       f"WHERE START_TS >= current_timestamp() - INTERVAL {days} DAYS ORDER BY START_TS DESC")

    def dq_latest(self):
        return self._q(f"SELECT CHECK_NAME, SEVERITY, STATUS, DETAIL FROM {self.cat}.etl.etl_dq_result "
                       f"WHERE BATCH_ID = (SELECT BATCH_ID FROM {self.cat}.etl.etl_dq_result ORDER BY CREATED_DT DESC LIMIT 1)")

    def jobs(self):
        return self._q(f"SELECT LAYER, SRC_TYPE, SRC_PATH, SCRIPT, JOB_NAME FROM {self.cat}.etl.etl_job WHERE ACTIVE_FLG = 1")

    def all_schema_tables(self):
        return self._q(f"SELECT table_schema AS schema_name, table_name FROM {self.IS}.tables WHERE table_schema NOT IN ('information_schema')")
