# Surge benchmark (winter holiday / long weekend at 5x volume)

Data set: 377,127 source rows over 21 days (267,162 bookings, 93,978 stays, 14,202 reviews, 1,785 inventory rows). Days 2026-12-24 to 2026-12-30 use 5x booking volume; the 14 days before are normal. Single PostgreSQL 16 instance, 1 CPU core, 3 GB RAM, pipeline running on the same machine.

## Full nightly run per day (extract, quality checks, stage, upsert, reconcile)

| Date | Type | Source rows | Seconds |
|---|---|---|---|
| 2026-12-10 | normal | 5,161 | 1.1 |
| 2026-12-11 | normal | 6,389 | 1.3 |
| 2026-12-12 | normal | 6,419 | 1.1 |
| 2026-12-13 | normal | 6,730 | 1.0 |
| 2026-12-14 | normal | 7,192 | 1.3 |
| 2026-12-15 | normal | 7,906 | 1.2 |
| 2026-12-16 | normal | 8,393 | 1.2 |
| 2026-12-17 | normal | 9,028 | 1.6 |
| 2026-12-18 | normal | 9,206 | 1.7 |
| 2026-12-19 | normal | 10,569 | 1.9 |
| 2026-12-20 | normal | 9,362 | 1.4 |
| 2026-12-21 | normal | 10,400 | 1.7 |
| 2026-12-22 | normal | 10,153 | 1.7 |
| 2026-12-23 | normal | 9,539 | 1.2 |
| 2026-12-24 | SURGE 5x | 31,317 | 4.1 |
| 2026-12-25 | SURGE 5x | 35,822 | 4.7 |
| 2026-12-26 | SURGE 5x | 34,958 | 5.8 |
| 2026-12-27 | SURGE 5x | 36,405 | 4.2 |
| 2026-12-28 | SURGE 5x | 40,051 | 5.0 |
| 2026-12-29 | SURGE 5x | 41,165 | 4.3 |
| 2026-12-30 | SURGE 5x | 40,962 | 4.6 |

Normal day: 9,539 rows in 1.2 s. Peak surge day 2026-12-29: 41,165 rows in 4.3 s. Slowest day overall: 5.8 s against a 1800 s (30 minute) window = 0.3% of the window.

Result: PASS - every day fits the 30 minute window.

## COPY batch size on the peak day (2026-12-29, all four feeds, best of 2 re-runs)

| Rows per COPY chunk | Seconds |
|---|---|
| 1,000 | 4.28 |
| 5,000 | 3.6 |
| 20,000 | 3.95 |
| 50,000 | 3.68 |
| 100,000 | 3.87 |

## Notes

* Booking volume is exactly 5x on the surge days. Stays and reviews follow bookings with a lag (guests check out after they book), so total rows per day reach about 4x the normal day during the first surge week; if all four feeds were 5x the run would take roughly 6 s, because the load scales close to linearly with rows.
* The run is far below the 30 minute window, so no further partition or index tuning was needed. Batch size made little difference (3.6 s to 4.3 s); 50,000 rows per COPY chunk is the default.
* Numbers are from one 1-core / 3 GB machine with PostgreSQL and the pipeline on the same host, so they are an indication, not a production guarantee.
