# Data Quality Report

Generated 2026-12-11 20:20 from the ops tables. Batch dates 2026-10-01 to 2026-11-14 (45 days).

## 1. Success criteria

| Criterion | Result | Status |
|---|---|---|
| Duplicate facts (keys appearing more than once, all fact tables + dim_guest) | 0 | PASS |
| Largest daily reconciliation difference (limit 0.1%) | 0.0000% | PASS |
| Reconciliation checks that did not match | 0 of 180 | PASS |
| Quality failures/warnings without a matching alert | 0 of 1134 | PASS |
| Failed loads left in run_log | 0 | PASS |

## 2. Load summary per feed

| Feed | Rows read | Loaded | Quarantined | Quarantine % | Avg load s/day | Max runs of one day |
|---|---|---|---|---|---|---|
| bookings | 253338 | 248879 | 4459 | 1.76 | 0.96 | 1 |
| guest_stays | 171778 | 168762 | 3016 | 1.76 | 0.46 | 1 |
| reviews | 30931 | 30385 | 546 | 1.77 | 2.20 | 1 |
| room_inventory | 3825 | 3690 | 135 | 3.53 | 0.08 | 1 |

Warehouse rows: bookings 245,659, stays 168,762, reviews 29,484, inventory 3,690.

## 3. Checks (summed over all days)

| Feed | Type | Check | Rows tested | Rows failed | Days with issue | Days |
|---|---|---|---|---|---|---|
| bookings | row_count | ROW_COUNT | 253338 | 0 | 0 | 45 |
| bookings | row_count | ROW_VOLUME | 253338 | 0 | 0 | 45 |
| bookings | null_key | NULL_GUEST_IDENTITY | 252643 | 346 | 45 | 45 |
| bookings | null_key | NULL_KEY | 253338 | 695 | 45 | 45 |
| bookings | referential | REF_PROPERTY | 252297 | 332 | 45 | 45 |
| bookings | referential | REF_ROOM_TYPE | 251965 | 347 | 45 | 45 |
| bookings | duplicate | DUP_KEY | 251618 | 354 | 45 | 45 |
| bookings | range | RANGE_AMOUNT | 250607 | 704 | 45 | 45 |
| bookings | range | RANGE_CURRENCY | 251264 | 328 | 45 | 45 |
| bookings | range | RANGE_DATES | 249903 | 652 | 45 | 45 |
| bookings | range | RANGE_GUESTS | 249251 | 372 | 45 | 45 |
| bookings | range | RANGE_STATUS | 250936 | 329 | 45 | 45 |
| guest_stays | row_count | ROW_COUNT | 171778 | 0 | 0 | 44 |
| guest_stays | row_count | ROW_VOLUME | 171778 | 0 | 1 | 45 |
| guest_stays | null_key | NULL_KEY | 171778 | 339 | 43 | 44 |
| guest_stays | referential | REF_BOOKING | 170791 | 340 | 43 | 44 |
| guest_stays | referential | REF_PROPERTY | 171439 | 321 | 43 | 44 |
| guest_stays | referential | REF_ROOM_TYPE | 171118 | 327 | 43 | 44 |
| guest_stays | duplicate | DUP_KEY | 170451 | 338 | 42 | 44 |
| guest_stays | range | RANGE_AMOUNT | 169121 | 359 | 43 | 44 |
| guest_stays | range | RANGE_CURRENCY | 170113 | 341 | 43 | 44 |
| guest_stays | range | RANGE_DATES | 169772 | 651 | 43 | 44 |
| reviews | row_count | ROW_COUNT | 30931 | 0 | 0 | 44 |
| reviews | row_count | ROW_VOLUME | 30931 | 0 | 1 | 45 |
| reviews | null_key | NULL_KEY | 30931 | 78 | 35 | 44 |
| reviews | referential | REF_BOOKING | 30769 | 93 | 37 | 44 |
| reviews | referential | REF_PROPERTY | 30853 | 84 | 37 | 44 |
| reviews | duplicate | DUP_KEY | 30676 | 101 | 36 | 44 |
| reviews | range | RANGE_DATES | 30478 | 93 | 34 | 44 |
| reviews | range | RANGE_RATING | 30575 | 97 | 34 | 44 |
| room_inventory | row_count | ROW_COUNT | 3825 | 0 | 0 | 45 |
| room_inventory | row_count | ROW_VOLUME | 3825 | 0 | 0 | 45 |
| room_inventory | null_key | NULL_KEY | 3825 | 6 | 6 | 45 |
| room_inventory | referential | REF_PROPERTY | 3819 | 8 | 7 | 45 |
| room_inventory | referential | REF_ROOM_TYPE | 3811 | 11 | 11 | 45 |
| room_inventory | duplicate | DUP_KEY | 3800 | 44 | 44 | 45 |
| room_inventory | range | RANGE_CURRENCY | 3756 | 12 | 12 | 45 |
| room_inventory | range | RANGE_RATE | 3704 | 14 | 14 | 45 |
| room_inventory | range | RANGE_ROOMS | 3744 | 40 | 32 | 45 |

## 4. Quarantine by reason code

| Feed | Reason | Rows | Amount (INR / units) |
|---|---|---|---|
| bookings | RANGE_AMOUNT | 704 | 504497517154.38 |
| bookings | NULL_KEY | 695 | 13143437.10 |
| bookings | RANGE_DATES | 652 | 12559622.58 |
| bookings | RANGE_GUESTS | 372 | 6764231.55 |
| bookings | DUP_KEY | 354 | 6599264.67 |
| bookings | REF_ROOM_TYPE | 347 | 6803448.33 |
| bookings | NULL_GUEST_IDENTITY | 346 | 6797368.56 |
| bookings | REF_PROPERTY | 332 | 6331130.65 |
| bookings | RANGE_STATUS | 329 | 6250973.25 |
| bookings | RANGE_CURRENCY | 328 | 0.00 |
| guest_stays | RANGE_DATES | 651 | 12599501.86 |
| guest_stays | RANGE_AMOUNT | 359 | 0.00 |
| guest_stays | RANGE_CURRENCY | 341 | 0.00 |
| guest_stays | REF_BOOKING | 340 | 7248032.13 |
| guest_stays | NULL_KEY | 339 | 6788550.56 |
| guest_stays | DUP_KEY | 338 | 6822338.13 |
| guest_stays | REF_ROOM_TYPE | 327 | 5723679.75 |
| guest_stays | REF_PROPERTY | 321 | 6079034.67 |
| reviews | DUP_KEY | 101 | 0.00 |
| reviews | RANGE_RATING | 97 | 0.00 |
| reviews | RANGE_DATES | 93 | 0.00 |
| reviews | REF_BOOKING | 93 | 0.00 |
| reviews | REF_PROPERTY | 84 | 0.00 |
| reviews | NULL_KEY | 78 | 0.00 |
| room_inventory | DUP_KEY | 44 | 302.00 |
| room_inventory | RANGE_ROOMS | 40 | 274.00 |
| room_inventory | RANGE_RATE | 14 | 118.00 |
| room_inventory | RANGE_CURRENCY | 12 | 83.00 |
| room_inventory | REF_ROOM_TYPE | 11 | 83.00 |
| room_inventory | REF_PROPERTY | 8 | 27.00 |
| room_inventory | NULL_KEY | 6 | 47.00 |

## 5. Reconciliation (source vs warehouse + quarantine)

| Feed | Days | Source rows | Warehouse + quarantine rows | Max row diff % | Max amount diff % | Mismatches |
|---|---|---|---|---|---|---|
| bookings | 45 | 253338 | 253338 | 0.0000 | 0.0000 | 0 |
| guest_stays | 45 | 171778 | 171778 | 0.0000 | 0.0000 | 0 |
| reviews | 45 | 30931 | 30931 | 0.0000 | 0.0000 | 0 |
| room_inventory | 45 | 3825 | 3825 | 0.0000 | 0.0000 | 0 |

## 6. Duplicate guest profiles

63,254 distinct source guest ids were resolved to 58,974 real guests (4,280 duplicate profiles merged).

## 7. Alerts raised

| Severity | Count |
|---|---|
| WARN | 1134 |
