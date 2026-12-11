"""Create the schema and load reference data (properties, room types, room-label map, FX, calendar)."""
from datetime import date, timedelta

import pandas as pd
from psycopg2.extras import execute_values

from . import config, db, entities

ROOM_TYPES = [("STD", "Standard", 2), ("DLX", "Deluxe", 3), ("SUP", "Superior", 3),
              ("FAM", "Family", 4), ("EXE", "Executive", 3), ("STE", "Suite", 4)]
HOLIDAYS = {(1, 1): "New Year's Day", (1, 14): "Magh Bihu", (1, 26): "Republic Day", (4, 14): "Bohag Bihu",
            (8, 15): "Independence Day", (10, 2): "Gandhi Jayanti", (12, 25): "Christmas"}  # fixed-date holidays only


def build_dim_date(start=date(2025, 1, 1), end=date(2030, 12, 31)):
    days = [start + timedelta(i) for i in range((end - start).days + 1)]
    off = [d.isoweekday() >= 6 or (d.month, d.day) in HOLIDAYS for d in days]
    long_we, i = [False] * len(days), 0
    while i < len(days):                      # runs of 3+ consecutive days off = long weekend
        if off[i]:
            j = i
            while j < len(days) and off[j]:
                j += 1
            if j - i >= 3:
                long_we[i:j] = [True] * (j - i)
            i = j
        else:
            i += 1
    return [(d, d.year, (d.month - 1) // 3 + 1, d.month, d.strftime("%B"), d.day, d.isoweekday(), d.strftime("%A"),
             d.isoweekday() >= 6, (d.month, d.day) in HOLIDAYS, HOLIDAYS.get((d.month, d.day)), long_we[k],
             (d.month == 12 and d.day >= 20) or (d.month == 1 and d.day <= 5)) for k, d in enumerate(days)]


def init_db(drop=False):
    with db.txn() as cur:
        if drop:
            cur.execute("DROP SCHEMA IF EXISTS stg, dwh, ops CASCADE")
    for f in sorted(config.DDL_DIR.glob("*.sql")):
        db.run_script(f)
    props = pd.read_csv(config.REF_DIR / "properties.csv", dtype=str)
    rmap = pd.read_csv(config.REF_DIR / "room_type_map.csv", dtype=str)
    fx = pd.read_csv(config.REF_DIR / "fx_rates.csv")
    with db.txn() as cur:
        execute_values(cur, "INSERT INTO dwh.dim_property (property_id, name, city, state, star_rating, quote_currency) VALUES %s "
                       "ON CONFLICT (property_id) DO UPDATE SET name=EXCLUDED.name, city=EXCLUDED.city, state=EXCLUDED.state, "
                       "star_rating=EXCLUDED.star_rating, quote_currency=EXCLUDED.quote_currency",
                       props[["property_id", "name", "city", "state", "star_rating", "quote_currency"]].values.tolist())
        execute_values(cur, "INSERT INTO dwh.dim_room_type (room_type_code, room_type_name, max_occupancy) VALUES %s "
                       "ON CONFLICT (room_type_code) DO UPDATE SET room_type_name=EXCLUDED.room_type_name, max_occupancy=EXCLUDED.max_occupancy",
                       ROOM_TYPES)
        rows = [(r.property_id, n, r.source_label, r.room_type_code)
                for r, n in zip(rmap.itertuples(), entities._norm(rmap.source_label))]
        execute_values(cur, "INSERT INTO dwh.ref_room_type_map (property_id, label_norm, source_label, room_type_code) VALUES %s "
                       "ON CONFLICT (property_id, label_norm) DO UPDATE SET source_label=EXCLUDED.source_label, room_type_code=EXCLUDED.room_type_code", rows)
        execute_values(cur, "INSERT INTO dwh.ref_fx_rate (rate_date, usd_inr) VALUES %s "
                       "ON CONFLICT (rate_date) DO UPDATE SET usd_inr=EXCLUDED.usd_inr",
                       [(r.rate_date, float(r.usd_inr)) for r in fx.itertuples()])
        execute_values(cur, "INSERT INTO dwh.dim_date VALUES %s ON CONFLICT (date_id) DO NOTHING", build_dim_date(), page_size=1000)
