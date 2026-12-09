"""Ported from NB_ETL_DATA_OPS (DataWriterUtils): overwrite / append / merge / period / scd2 writers."""
from delta.tables import DeltaTable
from pyspark.sql import functions as F

HIGH_DATE = "9999-12-31 00:00:00"
LOW_DATE = "1900-01-01 00:00:00"


class Writer:
    def __init__(self, spark, catalog):
        self.spark = spark
        self.catalog = catalog
        try:
            spark.conf.set("spark.databricks.delta.schema.autoMerge.enabled", "true")
        except Exception:
            pass  # not settable on some serverless runtimes

    def _fq(self, cfg):
        return f"{self.catalog}.{cfg['TGT_SCHEMA']}.{cfg['TGT_TABLE']}"

    def _exists(self, fq):
        return self.spark.catalog.tableExists(fq)

    @staticmethod
    def _keys(cfg):
        return [k.strip() for k in (cfg.get("INTEGRATION_KEY") or "").split("|") if k.strip()]

    def write(self, df, cfg, batch_id):
        df = df.withColumn("ETL_BATCH_ID", F.lit(str(batch_id))).withColumn("ETL_UPDATED_TS", F.current_timestamp())
        mode = (cfg["LOAD_TYPE"] or "").lower()
        fn = getattr(self, f"_{mode}", None)
        if fn is None:
            raise ValueError(f"Unsupported LOAD_TYPE '{mode}'")
        fn(df, cfg)
        return self.spark.table(self._fq(cfg)).count()

    # ---- load types ---------------------------------------------------
    def _overwrite(self, df, cfg):
        df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(self._fq(cfg))

    def _append(self, df, cfg):
        df.write.mode("append").option("mergeSchema", "true").saveAsTable(self._fq(cfg))

    def _merge(self, df, cfg):
        fq, keys = self._fq(cfg), self._keys(cfg)
        if not keys:
            raise ValueError("merge requires INTEGRATION_KEY")
        if not self._exists(fq):
            return self._overwrite(df, cfg)
        cond = " AND ".join(f"t.`{k}` <=> s.`{k}`" for k in keys)
        (DeltaTable.forName(self.spark, fq).alias("t").merge(df.alias("s"), cond)
            .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())

    def _period(self, df, cfg):
        """Delete the last PRUNE_DAY days (by DATE_COLUMN) then insert the refreshed window."""
        fq, col, days = self._fq(cfg), cfg["DATE_COLUMN"], int(cfg["PRUNE_DAY"] or 0)
        if not self._exists(fq):
            return self._overwrite(df, cfg)
        self.spark.sql(f"DELETE FROM {fq} WHERE `{col}` >= date_sub(current_date(), {days})")
        self._append(df, cfg)

    def _scd2(self, df, cfg):
        fq, keys = self._fq(cfg), self._keys(cfg)
        cols = [c.strip() for c in cfg["SCD2_COLUMN"].split("|")]
        df = df.withColumn("etl_hash", F.sha2(F.concat_ws("||", *[F.col(c).cast("string") for c in cols]), 256))
        # first version of a key starts at 1900 so as-of joins (fact date between from/to) also match historical facts
        meta = {"etl_current_flag": F.lit(1), "etl_effective_from_ts": F.lit(LOW_DATE).cast("timestamp"),
                "etl_effective_to_ts": F.lit(HIGH_DATE).cast("timestamp")}
        if not self._exists(fq):
            out = df
            for k, v in meta.items():
                out = out.withColumn(k, v)
            return out.write.saveAsTable(fq)

        tgt = self.spark.table(fq).where("etl_current_flag = 1").select(*keys, F.col("etl_hash").alias("_t_hash"))
        cond = [df[k] == tgt[k] for k in keys]
        changed = (df.join(tgt, cond, "left").where("_t_hash IS NULL OR _t_hash <> etl_hash")
                     .select(df["*"], tgt[keys[0]].alias("_exists")))
        mk = F.concat_ws("|", *[F.col(k).cast("string") for k in keys])
        # rows that close an existing version (merge key set) + rows that open a new version (merge key NULL)
        closers = changed.where("_exists IS NOT NULL").withColumn("_mk", mk).withColumn("_is_new", F.lit(False)).drop("_exists")
        openers = (changed.withColumn("_is_new", F.col("_exists").isNull()).drop("_exists")
                   .withColumn("_mk", F.lit(None).cast("string")))
        staged = closers.unionByName(openers)

        tgt_cols = [c for c in df.columns]
        insert_vals = {c: f"s.`{c}`" for c in tgt_cols}
        insert_vals.update({"etl_current_flag": "1",
                            "etl_effective_from_ts": f"CASE WHEN s._is_new THEN TIMESTAMP'{LOW_DATE}' ELSE current_timestamp() END",
                            "etl_effective_to_ts": f"TIMESTAMP'{HIGH_DATE}'"})
        t_key = "concat_ws('|', " + ", ".join(f"cast(t.`{k}` as string)" for k in keys) + ")"
        (DeltaTable.forName(self.spark, fq).alias("t").merge(staged.alias("s"), f"{t_key} = s._mk AND t.etl_current_flag = 1")
            .whenMatchedUpdate(set={"etl_current_flag": "0", "etl_effective_to_ts": "current_timestamp()"})
            .whenNotMatchedInsert(values=insert_vals).execute())
