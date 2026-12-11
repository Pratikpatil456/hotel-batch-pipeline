# Runbook - Hotel Batch Data Pipeline

Owner: data engineering. Schedule: nightly 01:30 IST (Airflow DAG `hotel_batch_nightly`). Target: finished inside 30 minutes; normal run takes seconds.

## 1. Where to look

| What | Where |
|---|---|
| Run status | Airflow UI (task colours), `ops.run_log` (one row per feed per day, with `runs` = how often it was re-run) |
| Alerts | `ops.alert_log`, Airflow task logs, webhook if `ALERT_WEBHOOK_URL` is set |
| Bad rows | `ops.quarantine` (reason code + original row as JSON) |
| Check results | `ops.dq_result` |
| Source vs warehouse | `ops.reconciliation` |
| Progress | `ops.watermark` (last loaded **and** reconciled day per feed) |
| Whole-system health | `python -m pipeline.run verify` / `report` |

```sql
-- yesterday's run
SELECT entity, status, rows_read, rows_staged, rows_quarantined, duration_s, runs, error FROM ops.run_log WHERE batch_date = current_date - 1;
-- what is being rejected and why
SELECT entity, reason_code, count(*) FROM ops.quarantine WHERE batch_date = current_date - 1 GROUP BY 1, 2 ORDER BY 3 DESC;
-- any reconciliation problem
SELECT * FROM ops.reconciliation WHERE status <> 'OK' ORDER BY batch_date DESC;
-- last alerts
SELECT created_at, severity, subject, message FROM ops.alert_log ORDER BY id DESC LIMIT 20;
```

## 2. Alerts and what they mean

| Alert subject | Severity | Meaning | Action |
|---|---|---|---|
| `Airflow task failed: ...` | ERROR | a task failed after all retries | section 3 |
| `Load failed: <feed>` | ERROR | the day's load for that feed rolled back | section 3 (F1, F2, F5) |
| `Reconciliation mismatch` | ERROR | source and warehouse + quarantine differ by 0.1% or more; watermark did not move | F4 |
| `DQ failure: <feed>/<CHECK>` | WARN | rows were quarantined by that check | F3 |
| `DQ warning: <feed>/ROW_VOLUME` | WARN | feed empty or below half of its 7-day median | F3 |

## 3. Failure recovery

Every day is safe to re-run: staging, quarantine and check results for that day are replaced, and the fact upserts do not create duplicates or roll back newer data.

* **F1 Source file missing or empty** (`FileNotFoundError`, `source feed is empty`). Check the upstream drop folder or ask the owner. Nothing was loaded. When the file arrives: clear the failed task in Airflow, or `python -m pipeline.run run --date YYYY-MM-DD`. Stays and reviews may legitimately be empty on a quiet day (warning only); bookings and inventory may not.
* **F2 Reviews API down or slow.** The client retries 4 times with back-off and Airflow retries 3 more times. If it still fails, check the API health, then re-run `load_reviews` for the date (or the CLI command above).
* **F3 Quality spike.** Look at `ops.quarantine` for the day. Typical causes: a new room label (add it to `ref/room_type_map.csv`, run `python -m pipeline.run init-db`, then re-run the day to release the rows), a new property (add to `ref/properties.csv`, same steps), a bad upstream export (ask the owner for a corrected file, then re-run). Normal quarantine rate is about 2%; investigate if one check jumps well above its usual level.
* **F4 Reconciliation mismatch.** Compare `src_rows` / `wh_rows` and the amounts in `ops.reconciliation`. Re-run the day; if it repeats, the source changed between the load and the check (re-run again) or something deleted warehouse rows (replay the day to restore them). The watermark does not move, so the next night retries the day automatically. Escalate if it persists after two re-runs.
* **F5 Database error mid-load** (connection lost, deadlock, disk full). The transaction rolled back; fix the cause and re-run.
* **F6 Duplicates suspected.** Run `python -m pipeline.run verify`; business keys are primary keys, so duplicates can only appear in the source (they are quarantined as `DUP_KEY`).
* **F7 Run longer than 30 minutes.** Check row counts for the day (surge?), database load and disk; raise `BATCH_SIZE` only if COPY dominates; consider more partitions or a larger instance.
* **F8 Airflow or the scheduler was down.** On restart the next scheduled run processes every date after the watermark, so no manual step is needed. Check that the gap days show in `ops.run_log`.
* **F9 A wrong file was loaded.** Replace the file and re-run the day: changed rows are corrected. Rows that were in the wrong file but are absent from the corrected one are **not** deleted; remove them manually (`DELETE ... WHERE last_batch_date = 'YYYY-MM-DD'` after checking) and re-run the day.

## 4. Backfills

* CLI: `python -m pipeline.run backfill --start 2026-10-05 --end 2026-10-12` (dates run in order, each is reconciled).
* Airflow: Trigger DAG w/ config `{"start_date": "2026-10-05", "end_date": "2026-10-12"}`; the run loads those dates one at a time and reconciles them in order.
* Backfilling older than the watermark does not move it back. Backfilling a gap just after the watermark moves it forward day by day. A range that would leave a gap leaves the watermark where it was.
* After a large backfill run `python -m pipeline.run verify`.

## 5. Housekeeping

* Staging keeps 14 days (`STAGE_RETENTION_DAYS`); reconciliation of older days needs the day re-run first.
* `fact_room_inventory` has monthly partitions to Dec 2027 plus a default partition; add new months before 2028. `dim_date` runs to 2030.
* `ref/fx_rates.csv` must stay current: a USD row on a day after the last known rate is quarantined as `RANGE_AMOUNT`.
* Back up the `dwh` and `ops` schemas; `stg` can be rebuilt from source.

## 6. Configuration

`WAREHOUSE_DSN`, `REVIEWS_API_URL`, `DATA_DIR`, `BATCH_SIZE` (50,000), `RECON_TOLERANCE_PCT` (0.1), `STAGE_RETENTION_DAYS` (14), `API_RETRY_BASE_S` (1), `ALERT_WEBHOOK_URL`.
