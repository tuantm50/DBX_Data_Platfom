# Repository Index

This document is a navigation map for the Databricks dairy sales and distribution sample platform. For the full architecture, data model, setup commands, and known limits, see [README.md](README.md).

## Start Here

| If you need to... | Start with... |
|---|---|
| Understand the platform and run it | [README.md](README.md) |
| Configure bundle targets and variables | [databricks.yml](databricks.yml) |
| Define schemas, volumes, and Lakeflow jobs | [resources/](resources/) |
| Change job metadata, dependencies, or load behavior | [metadata/etl_job.csv](metadata/etl_job.csv) |
| Follow the daily orchestration path | [resources/jobs.yml](resources/jobs.yml) |
| Change a source-to-target transformation | [src/sql/](src/sql/) |
| Change a load strategy or source reader | [src/lighthouse/](src/lighthouse/) |
| Review Gold-layer data-quality rules | [src/quality/dq_checks.py](src/quality/dq_checks.py) |

## Runtime Flow

The main scheduled workflow is defined in [resources/jobs.yml](resources/jobs.yml):

1. `ingest_api` refreshes holiday source data.
2. `bronze`, `silver`, and `gold` invoke [src/orchestrator/orch_master.py](src/orchestrator/orch_master.py) for each layer.
3. Each orchestrator reads active job rows from `etl.etl_job`, resolves same-layer dependencies, and runs ready jobs concurrently.
4. [src/lighthouse/job_runner.py](src/lighthouse/job_runner.py) reads each job's source, applies configured duplicate checks, writes its target, updates the extraction watermark, and logs the outcome.
5. [src/quality/dq_checks.py](src/quality/dq_checks.py) records HARD and SOFT checks; HARD failures fail the task.
6. [src/orchestrator/end_batch.py](src/orchestrator/end_batch.py) summarizes job outcomes in `etl.etl_batch`.

## Directory Map

| Path | Responsibility |
|---|---|
| [resources/](resources/) | Databricks Asset Bundle resource definitions: jobs, schemas, and volumes |
| [metadata/](metadata/) | CSV source of truth for metadata-driven ETL jobs |
| [src/ingest/](src/ingest/) | External API and Kafka ingestion |
| [src/lighthouse/](src/lighthouse/) | ETL controller, source/job runner, load writers, Kafka helpers, and synthetic data universe |
| [src/orchestrator/](src/orchestrator/) | Layer orchestration and end-of-batch summary |
| [src/quality/](src/quality/) | Post-Gold data-quality gate |
| [src/runner/](src/runner/) | Entry point to run one metadata-defined job manually |
| [src/setup/](src/setup/) | Control-table initialization, metadata loading, sample generation, and demo source setup |
| [src/sql/](src/sql/) | Silver transformations and Gold dimensions, facts, and aggregates |
| [docs/](docs/) | Additional project documentation |
| `_BRZ/`, `_SIL/`, `_GLD/`, `_ETL/` | Legacy Fabric notebooks retained for reference |

## Change Routing

- **Add or alter a pipeline job:** update [metadata/etl_job.csv](metadata/etl_job.csv); the setup task synchronizes it into `etl.etl_job`.
- **Change source ingestion:** inspect [src/lighthouse/job_runner.py](src/lighthouse/job_runner.py) for metadata-driven file/JDBC/SQL reads, or the relevant module in [src/ingest/](src/ingest/) for API/Kafka ingestion.
- **Change target loading:** inspect [src/lighthouse/data_ops.py](src/lighthouse/data_ops.py) for `overwrite`, `append`, `merge`, `period`, and `scd2` writers.
- **Change table logic:** edit the relevant SQL file under [src/sql/](src/sql/), then confirm its job metadata and dependencies.
- **Change a quality rule:** update [src/quality/dq_checks.py](src/quality/dq_checks.py).
- **Change bundle resources:** edit the matching file under [resources/](resources/) and validate with `databricks bundle validate --strict --target dev`.

## Data Layers

- **Landing:** raw source files and system/checkpoint files in Unity Catalog volumes.
- **Bronze:** source-shaped data in `brz`; file feeds are generally replaced, while incremental JDBC/Kafka feeds append.
- **Silver:** typed and conformed entities and facts in `sil`; key entities use SCD2 where history is needed.
- **Gold:** BI dimensions, facts, and aggregates in `gld`.
- **Control:** job configuration, logs, batch results, and DQ results in `etl`.