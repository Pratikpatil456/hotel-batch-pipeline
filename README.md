# Hotel Batch Data Pipeline

An incremental, monitored ETL pipeline for a fictional Guwahati online travel agency. Every night it loads booking, room-inventory, guest-stay and review data from 14 properties into a PostgreSQL star schema. Any day can be re-run safely.

Stack: Python (pandas, psycopg2), PostgreSQL 16, Apache Airflow 2.10, Docker.

![flow](docs/pipeline_flow.png)

## Quick start

```bash
# A) Local (needs Python 3.11+ and a running PostgreSQL with database hotel_dw)
pip install -r requirements.txt
cp .env.example .env && export $(grep -v '^#' .env | xargs)     # or set WAREHOUSE_DSN yourself
python tools/generate_data.py                                    # ~460k rows, 45 days, into ./data
python tools/mock_api.py &                                       # stands in for the reviews API (port 8000)
python -m pipeline.run init-db --drop                            # schemas, partitions, reference data
python -m pipeline.run backfill --start 2026-10-01 --end 2026-11-14
python -m pipeline.run report                                    # writes docs/data_quality_report.md
pytest -q                                                        # 10 end-to-end tests

# B) Docker (PostgreSQL + reviews API + Airflow UI on http://localhost:8080)
mkdir -p data && chmod 777 data                                  # the container user must be able to write here
docker compose run --rm generate
docker compose up -d --build
docker compose logs airflow | grep -i password                   # Airflow admin password
```

| Command | What it does |
|---|---|
| `python -m pipeline.run run --date D` | load + reconcile one day (re-runnable) |
| `python -m pipeline.run incremental --date D` | everything after the watermark up to D (catch-up) |
| `python -m pipeline.run backfill --start S --end E` | explicit date range |
| `python -m pipeline.run reconcile --date D` | re-check source vs warehouse |
| `python -m pipeline.run verify` / `report` | success criteria / full quality report |
| `python -m tools.benchmark` | 5x winter-holiday surge test |

## How it works

1. **Extract** - three daily CSV files per date and a paginated reviews API (`updated_since` / `updated_before` window, 4 attempts with exponential back-off).
2. **Parse and clean** - types, trimming, USD to INR at that day's rate, property-specific room labels mapped to 6 canonical types, a golden `guest_key` (hash of normalised e-mail, else phone) so duplicate guest profiles become one guest.
3. **Quality checks** (order matters, a row is quarantined for the first check it fails, so every row ends in exactly one place):

| Type | Checks |
|---|---|
| Row counts | rows read = staged + quarantined; low-volume / empty-feed warning (< 50% of 7-day median) |
| Null keys | `NULL_KEY`, `NULL_GUEST_IDENTITY` |
| Referential integrity | `REF_PROPERTY`, `REF_ROOM_TYPE`, `REF_BOOKING` (stays and reviews must point to a loaded booking) |
| Duplicates | `DUP_KEY` (newest `updated_at` wins, the rest are quarantined) |
| Out-of-range | `RANGE_CURRENCY`, `RANGE_STATUS`, `RANGE_AMOUNT`, `RANGE_DATES`, `RANGE_GUESTS`, `RANGE_ROOMS`, `RANGE_RATE`, `RANGE_RATING` |

   Bad rows go to `ops.quarantine` with a reason code and the original row as JSON. Every failed or warning check is written to `ops.dq_result` and raises an alert (`ops.alert_log`, log line, optional webhook).
4. **Stage** - good rows are loaded with `COPY` into UNLOGGED `stg.*` tables, replacing that batch date.
5. **Upsert** - set-based `INSERT .. SELECT .. ON CONFLICT DO UPDATE` into the star schema, in the same transaction.
6. **Reconcile** - source totals (fresh re-read: row count and amount in INR / rooms) are compared with warehouse + quarantine totals per day and feed. Difference must be below 0.1% (here it is exactly 0). Only a passing day advances the watermark.

### Data model

![model](docs/data_model.png)

Mermaid version: `docs/data_model.mmd`. DDL: `ddl/*.sql`.

### Incremental strategy and why

* **Unit of work = one feed for one day**, loaded in one transaction. A failure rolls back; nothing is half-loaded.
* **Watermark** (`ops.watermark`, per feed) = last date that was loaded **and** reconciled with no gap before it. The nightly run plans every date after the watermark up to the run date, so missed nights catch up on their own. Moving the watermark only after reconciliation means a day that loaded but did not reconcile is retried automatically. A date that would leave a gap never moves it.
* **Idempotent upserts** keyed on business keys (`booking_id`, `stay_id`, `review_id`, property + room type + date). A row is only overwritten by an equal-or-newer `updated_at`, so replaying an old day can never roll back a newer amendment. `batch_date` keeps the first batch that created the row, `last_batch_date` the last that changed it.
* **Why not truncate-and-reload the facts?** History is large, amendments and review edits arrive days later, and a full reload would make every night as slow as the first.
* **Why not row-level CDC?** The sources are daily files plus an API; there is no change log. The `updated_at` window on the API and the per-day files give the same result with less machinery.
* **Trade-off:** rows that disappear from the source are not deleted (there are no tombstones in the feeds); this is listed in the runbook. Data older than the watermark is handled with the backfill command.

### Performance choices and trade-offs

* `COPY` into UNLOGGED staging (no WAL; staging can be lost in a crash but is always rebuilt from source).
* One set-based upsert per feed instead of row-by-row statements.
* Hash partitions (4) on the large facts keep each primary-key index small and keep a unique business key; monthly range partitions on inventory so a day touches one small partition.
* Only the primary keys plus six analytic indexes: every extra index slows the nightly upsert.
* Measured (`docs/benchmark_results.md`): bookings at 5x, slowest day 5.8 s against a 30 minute window; COPY batch size made little difference (3.6 to 4.3 s), default 50,000 rows.

## Orchestration

`dags/hotel_batch_dag.py` - `check_sources -> load_bookings -> [load_room_inventory, load_guest_stays, load_reviews] -> reconcile`, scheduled 01:30 IST, 3 retries with exponential back-off, 30 minute task timeout, failure callback that raises an alert. Dates are dynamically mapped and loaded one at a time.
**Backfill mode:** trigger the DAG with config `{"start_date": "2026-10-05", "end_date": "2026-10-12"}`.

## Results (45 days, 459,872 source rows, `docs/data_quality_report.md`)

| Success criterion | Result |
|---|---|
| Zero duplicate facts | 0 duplicate keys in all fact tables and dim_guest |
| Daily reconciliation difference below 0.1% | 0.0000% on all 180 feed-days |
| Every quality failure logged and alerted | 1,134 failed/warning checks, 1,134 alerts (0 missing) |
| Re-run safety | re-running old and new days leaves all counts and sums unchanged (test) |
| Surge | 5x bookings, slowest day 5.8 s (limit 1,800 s) |

The task text splits "0.1 percent" over two lines ("below 0." / "1 percent"); it is read here as 0.1%.

## Tested and not tested

Tested here: PostgreSQL 16, Python 3.12, pandas 2.1.4, 10 pytest end-to-end tests (including API failures, replay, tampering), the DAG in a real Airflow 2.10.3 (backfill mode, scheduled mode, a failing gap case), and the 5x benchmark.
Not tested here: the Dockerfile and docker-compose.yml could not be run in the build environment (no Docker), so run `docker compose up --build` once before relying on them. The reviews API is a local mock that follows the same contract.

## Layout

`pipeline/` core code - `dags/` Airflow DAG - `ddl/` SQL - `ref/` reference data - `tools/` data generator, mock API, benchmark, diagrams - `tests/` - `docs/` runbook, quality report, benchmark, diagrams.
