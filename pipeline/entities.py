"""One Spec per source feed: parsing/cleaning, quality checks, staging columns, upsert SQL, reconciliation SQL."""
import hashlib
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

LO, HI = pd.Timestamp("2025-01-01"), pd.Timestamp("2030-12-31")   # range covered by dwh.dim_date
STATUSES = ["CONFIRMED", "CANCELLED", "NO_SHOW"]


# ---------------------------------------------------------------- parsing helpers
def clean(raw):
    """Trim whitespace and turn empty strings into NaN."""
    out = raw.apply(lambda c: c.str.strip())
    return out.mask(out == "").astype(object)


def _num(s): return pd.to_numeric(s, errors="coerce")
def _date(s): return pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
def _ts(s): return pd.to_datetime(s, format="%Y-%m-%d %H:%M:%S", errors="coerce")
def _norm(s): return s.str.lower().str.replace(r"[^a-z0-9]+", " ", regex=True).str.strip()
def _isint(s, lo, hi): return s.between(lo, hi) & (s % 1 == 0)
def _md5(x): return hashlib.md5(x.encode()).hexdigest()


def _fx(ctx, currency, dates):
    """INR -> 1.0, USD -> USD/INR rate of that day (last known rate if the day is missing), else NaN."""
    usd = ctx.fx.reindex(pd.DatetimeIndex(dates)).to_numpy()
    return np.where(currency == "INR", 1.0, np.where(currency == "USD", usd, np.nan))


def _guest_key(email, phone):
    """Golden key for a guest: normalised e-mail, else 10-digit phone. Duplicate profiles collapse to one key."""
    e = email.where(email.str.contains("@", na=False))
    p = phone.where(phone.str.len() == 10)
    ek = e.map(lambda x: "e:" + _md5(x), na_action="ignore")
    pk = p.map(lambda x: "p:" + _md5(x), na_action="ignore")
    return ek.fillna(pk)


def _rooms(ctx, c):
    return [ctx.room_map.get(k) for k in zip(c.property_id, _norm(c.room_type_label))]


# ---------------------------------------------------------------- check functions fn(df, alive, ctx) -> bool Series
def null_any(*cols): return lambda d, a, x: d[list(cols)].isna().any(axis=1)
def unknown_property(d, a, x): return ~d.property_id.isin(x.properties)
def unmapped_room(d, a, x): return d.room_type_code.isna()
def bad_currency(d, a, x): return ~d.currency.isin(["INR", "USD"])


def missing_booking(d, a, x):
    ids = d.loc[a & d.booking_id.notna(), "booking_id"].unique().tolist()
    return ~d.booking_id.isin(x.existing_bookings(ids))


def dup(*cols):
    """Rows sharing a business key: keep the newest (updated_at, then file order), quarantine the rest."""
    def f(d, a, x):
        flag = d[a].sort_values("updated_at", kind="stable").duplicated(list(cols), keep="last")
        return flag.reindex(d.index, fill_value=False)
    return f


# ---------------------------------------------------------------- bookings
def _amt_bookings(c, ctx):
    return (_num(c.total_amount) * _fx(ctx, c.currency.str.upper(), _ts(c.booking_ts).dt.normalize())).round(2)


def parse_bookings(raw, ctx):
    c = clean(raw)
    d = pd.DataFrame(index=c.index)
    for k in ("booking_id", "property_id", "guest_id", "channel"):
        d[k] = c[k]
    d["status"] = c.status.str.upper()
    d["currency"] = c.currency.str.upper()
    d["guest_name"] = c.guest_name.str.replace(r"\s+", " ", regex=True).str.title()
    d["guest_email"] = c.guest_email.str.lower()
    d["guest_phone"] = c.guest_phone.str.replace(r"\D", "", regex=True).str[-10:]
    d["guest_key"] = _guest_key(d.guest_email, d.guest_phone)
    d["booking_ts"] = _ts(c.booking_ts)
    d["booking_date"] = d.booking_ts.dt.normalize()
    d["check_in_date"], d["check_out_date"] = _date(c.check_in_date), _date(c.check_out_date)
    d["nights"] = (d.check_out_date - d.check_in_date).dt.days
    d["num_guests"] = _num(c.num_guests)
    d["rate_per_night"], d["total_amount"] = _num(c.rate_per_night), _num(c.total_amount)
    d["updated_at"] = _ts(c.updated_at)
    d["room_type_code"] = _rooms(ctx, c)
    d["fx_rate"] = _fx(ctx, d.currency, d.booking_date)
    d["amount_inr"] = d["_amount"] = _amt_bookings(c, ctx)
    d["rate_inr"] = (d.rate_per_night * d.fx_rate).round(2)
    return d


def _bad_booking_dates(d, a, x):
    ok = (d.nights.between(1, 30) & d.booking_date.between(LO, HI)
          & (d.check_in_date >= d.booking_date - pd.Timedelta(days=1))
          & (d.check_in_date <= d.booking_date + pd.Timedelta(days=400)))
    return ~ok


BOOKING_CHECKS = [
    ("null_key", "NULL_KEY", null_any("booking_id", "property_id", "guest_id", "booking_ts", "updated_at")),
    ("null_key", "NULL_GUEST_IDENTITY", lambda d, a, x: d.guest_key.isna()),
    ("referential", "REF_PROPERTY", unknown_property),
    ("referential", "REF_ROOM_TYPE", unmapped_room),
    ("duplicate", "DUP_KEY", dup("booking_id")),
    ("range", "RANGE_CURRENCY", bad_currency),
    ("range", "RANGE_STATUS", lambda d, a, x: ~d.status.isin(STATUSES)),
    ("range", "RANGE_AMOUNT", lambda d, a, x: ~(d.amount_inr.between(300, 10_000_000) & d.rate_inr.between(300, 250_000))),
    ("range", "RANGE_DATES", _bad_booking_dates),
    ("range", "RANGE_GUESTS", lambda d, a, x: ~_isint(d.num_guests, 1, 10)),
]


# ---------------------------------------------------------------- room inventory
def _amt_inventory(c, ctx):
    return _num(c.available_rooms)          # reconciliation measure = rooms available


def parse_inventory(raw, ctx):
    c = clean(raw)
    d = pd.DataFrame(index=c.index)
    d["property_id"], d["room_type_label"] = c.property_id, c.room_type_label
    d["room_type_code"] = _rooms(ctx, c)
    d["inventory_date"] = _date(c.inventory_date)
    d["total_rooms"], d["available_rooms"] = _num(c.total_rooms), _num(c.available_rooms)
    d["base_rate"], d["currency"] = _num(c.base_rate), c.currency.str.upper()
    d["updated_at"] = _ts(c.updated_at)
    d["fx_rate"] = _fx(ctx, d.currency, d.inventory_date)
    d["base_rate_inr"] = (d.base_rate * d.fx_rate).round(2)
    d["_amount"] = _amt_inventory(c, ctx)
    return d


INVENTORY_CHECKS = [
    ("null_key", "NULL_KEY", null_any("property_id", "room_type_label", "inventory_date", "updated_at")),
    ("referential", "REF_PROPERTY", unknown_property),
    ("referential", "REF_ROOM_TYPE", unmapped_room),
    ("duplicate", "DUP_KEY", dup("property_id", "room_type_code", "inventory_date")),
    ("range", "RANGE_CURRENCY", bad_currency),
    ("range", "RANGE_ROOMS", lambda d, a, x: ~(_isint(d.total_rooms, 1, 500) & _isint(d.available_rooms, 0, 500)
                                              & (d.available_rooms <= d.total_rooms) & d.inventory_date.between(LO, HI))),
    ("range", "RANGE_RATE", lambda d, a, x: ~d.base_rate_inr.between(300, 250_000)),
]


# ---------------------------------------------------------------- guest stays
def _amt_stays(c, ctx):
    return (_num(c.amount_charged) * _fx(ctx, c.currency.str.upper(), _date(c.actual_check_out))).round(2)


def parse_stays(raw, ctx):
    c = clean(raw)
    d = pd.DataFrame(index=c.index)
    for k in ("stay_id", "booking_id", "property_id", "room_number"):
        d[k] = c[k]
    d["room_type_label"] = c.room_type_label
    d["room_type_code"] = _rooms(ctx, c)
    d["check_in_date"], d["check_out_date"] = _date(c.actual_check_in), _date(c.actual_check_out)
    d["nights"], d["currency"] = _num(c.nights), c.currency.str.upper()
    d["amount_charged"] = _num(c.amount_charged)
    d["updated_at"] = _ts(c.updated_at)
    d["fx_rate"] = _fx(ctx, d.currency, d.check_out_date)
    d["amount_inr"] = d["_amount"] = _amt_stays(c, ctx)
    return d


STAY_CHECKS = [
    ("null_key", "NULL_KEY", null_any("stay_id", "booking_id", "property_id", "room_type_label", "updated_at")),
    ("referential", "REF_PROPERTY", unknown_property),
    ("referential", "REF_ROOM_TYPE", unmapped_room),
    ("referential", "REF_BOOKING", missing_booking),
    ("duplicate", "DUP_KEY", dup("stay_id")),
    ("range", "RANGE_CURRENCY", bad_currency),
    ("range", "RANGE_DATES", lambda d, a, x: ~(_isint(d.nights, 1, 30) & d.check_out_date.between(LO, HI)
                                              & ((d.check_out_date - d.check_in_date).dt.days == d.nights))),
    ("range", "RANGE_AMOUNT", lambda d, a, x: ~d.amount_inr.between(300, 10_000_000)),
]


# ---------------------------------------------------------------- reviews (API)
def _amt_reviews(c, ctx):
    return pd.Series(0.0, index=c.index)    # no monetary measure: reconciled on row counts only


def parse_reviews(raw, ctx):
    c = clean(raw)
    d = pd.DataFrame(index=c.index)
    for k in ("review_id", "booking_id", "property_id"):
        d[k] = c[k]
    d["rating"] = _num(c.rating)
    d["review_text"] = c.review_text.str[:1000]
    d["review_date"], d["updated_at"] = _date(c.review_date), _ts(c.updated_at)
    d["_amount"] = _amt_reviews(c, ctx)
    return d


REVIEW_CHECKS = [
    ("null_key", "NULL_KEY", null_any("review_id", "booking_id", "property_id", "updated_at")),
    ("referential", "REF_PROPERTY", unknown_property),
    ("referential", "REF_BOOKING", missing_booking),
    ("duplicate", "DUP_KEY", dup("review_id")),
    ("range", "RANGE_RATING", lambda d, a, x: ~_isint(d.rating, 1, 5)),
    ("range", "RANGE_DATES", lambda d, a, x: ~(d.review_date.between(LO, HI) & (d.review_date <= d.updated_at.dt.normalize()))),
]


# ---------------------------------------------------------------- SQL: idempotent upserts
def _upsert_sql(target, conflict, cols, from_sql):
    """INSERT .. SELECT .. ON CONFLICT DO UPDATE. A row is only overwritten by an equal-or-newer updated_at,
    so replaying an old day can never roll a newer version back. batch_date (first seen) is never changed."""
    tcols = [c for c, _ in cols] + ["batch_date", "last_batch_date"]
    exprs = [e for _, e in cols] + ["s.batch_date", "s.batch_date"]
    skip = {c.strip() for c in conflict.split(",")} | {"batch_date"}
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in tcols if c not in skip)
    return (f"INSERT INTO {target} AS f ({', '.join(tcols)}) SELECT {', '.join(exprs)} {from_sql} "
            f"ON CONFLICT ({conflict}) DO UPDATE SET {sets} WHERE EXCLUDED.updated_at >= f.updated_at")


_DIMS = ("JOIN dwh.dim_property p ON p.property_id = s.property_id "
         "JOIN dwh.dim_room_type r ON r.room_type_code = s.room_type_code ")

GUEST_SQL = """
INSERT INTO dwh.dim_guest AS g (guest_key, full_name, email, phone, first_seen_date, last_seen_date, updated_at)
SELECT DISTINCT ON (guest_key) guest_key, guest_name, guest_email, guest_phone,
       MIN(booking_date) OVER (PARTITION BY guest_key), MAX(booking_date) OVER (PARTITION BY guest_key), updated_at
FROM stg.bookings WHERE batch_date = %(d)s ORDER BY guest_key, updated_at DESC
ON CONFLICT (guest_key) DO UPDATE SET
  full_name = CASE WHEN EXCLUDED.updated_at >= g.updated_at THEN COALESCE(EXCLUDED.full_name, g.full_name) ELSE COALESCE(g.full_name, EXCLUDED.full_name) END,
  email     = CASE WHEN EXCLUDED.updated_at >= g.updated_at THEN COALESCE(EXCLUDED.email, g.email)         ELSE COALESCE(g.email, EXCLUDED.email) END,
  phone     = CASE WHEN EXCLUDED.updated_at >= g.updated_at THEN COALESCE(EXCLUDED.phone, g.phone)         ELSE COALESCE(g.phone, EXCLUDED.phone) END,
  first_seen_date = LEAST(g.first_seen_date, EXCLUDED.first_seen_date),
  last_seen_date  = GREATEST(g.last_seen_date, EXCLUDED.last_seen_date),
  updated_at      = GREATEST(g.updated_at, EXCLUDED.updated_at)"""

XREF_SQL = """
INSERT INTO dwh.guest_xref (source_guest_id, guest_sk)
SELECT DISTINCT ON (s.guest_id) s.guest_id, g.guest_sk
FROM stg.bookings s JOIN dwh.dim_guest g ON g.guest_key = s.guest_key
WHERE s.batch_date = %(d)s ORDER BY s.guest_id, s.updated_at DESC
ON CONFLICT (source_guest_id) DO UPDATE SET guest_sk = EXCLUDED.guest_sk"""

BOOKING_SQL = _upsert_sql(
    "dwh.fact_booking", "booking_id",
    [("booking_id", "s.booking_id"), ("property_sk", "p.property_sk"), ("room_type_sk", "r.room_type_sk"),
     ("guest_sk", "g.guest_sk"), ("booking_date", "s.booking_date"), ("check_in_date", "s.check_in_date"),
     ("check_out_date", "s.check_out_date"), ("nights", "s.nights"), ("num_guests", "s.num_guests"),
     ("channel", "s.channel"), ("status", "s.status"), ("currency", "s.currency"),
     ("rate_per_night", "s.rate_per_night"), ("total_amount", "s.total_amount"), ("fx_rate", "s.fx_rate"),
     ("total_amount_inr", "s.amount_inr"), ("rate_per_night_inr", "s.rate_inr"), ("updated_at", "s.updated_at")],
    "FROM stg.bookings s " + _DIMS + "JOIN dwh.dim_guest g ON g.guest_key = s.guest_key WHERE s.batch_date = %(d)s")

INVENTORY_SQL = _upsert_sql(
    "dwh.fact_room_inventory", "property_sk, room_type_sk, inventory_date",
    [("property_sk", "p.property_sk"), ("room_type_sk", "r.room_type_sk"), ("inventory_date", "s.inventory_date"),
     ("total_rooms", "s.total_rooms"), ("available_rooms", "s.available_rooms"), ("base_rate", "s.base_rate"),
     ("currency", "s.currency"), ("fx_rate", "s.fx_rate"), ("base_rate_inr", "s.base_rate_inr"),
     ("updated_at", "s.updated_at")],
    "FROM stg.room_inventory s " + _DIMS + "WHERE s.batch_date = %(d)s")

STAY_SQL = _upsert_sql(
    "dwh.fact_guest_stay", "stay_id",
    [("stay_id", "s.stay_id"), ("booking_id", "s.booking_id"), ("property_sk", "p.property_sk"),
     ("room_type_sk", "r.room_type_sk"), ("guest_sk", "b.guest_sk"), ("room_number", "s.room_number"),
     ("check_in_date", "s.check_in_date"), ("check_out_date", "s.check_out_date"), ("nights", "s.nights"),
     ("currency", "s.currency"), ("amount_charged", "s.amount_charged"), ("fx_rate", "s.fx_rate"),
     ("amount_charged_inr", "s.amount_inr"), ("updated_at", "s.updated_at")],
    "FROM stg.guest_stays s " + _DIMS + "JOIN dwh.fact_booking b ON b.booking_id = s.booking_id WHERE s.batch_date = %(d)s")

REVIEW_SQL = _upsert_sql(
    "dwh.fact_review", "review_id",
    [("review_id", "s.review_id"), ("booking_id", "s.booking_id"), ("property_sk", "p.property_sk"),
     ("guest_sk", "b.guest_sk"), ("rating", "s.rating"), ("review_text", "s.review_text"),
     ("review_date", "s.review_date"), ("updated_at", "s.updated_at")],
    "FROM stg.reviews s JOIN dwh.dim_property p ON p.property_id = s.property_id "
    "JOIN dwh.fact_booking b ON b.booking_id = s.booking_id WHERE s.batch_date = %(d)s")

# Reconciliation: warehouse rows/amounts for the keys that were staged for the day
RECON = {
    "bookings": "SELECT count(*), COALESCE(sum(f.total_amount_inr), 0) FROM dwh.fact_booking f "
                "JOIN stg.bookings s ON s.booking_id = f.booking_id WHERE s.batch_date = %(d)s",
    "room_inventory": "SELECT count(*), COALESCE(sum(f.available_rooms), 0) FROM dwh.fact_room_inventory f "
                      "JOIN dwh.dim_property p ON p.property_sk = f.property_sk "
                      "JOIN dwh.dim_room_type r ON r.room_type_sk = f.room_type_sk "
                      "JOIN stg.room_inventory s ON s.property_id = p.property_id AND s.room_type_code = r.room_type_code "
                      "AND s.inventory_date = f.inventory_date WHERE s.batch_date = %(d)s",
    "guest_stays": "SELECT count(*), COALESCE(sum(f.amount_charged_inr), 0) FROM dwh.fact_guest_stay f "
                   "JOIN stg.guest_stays s ON s.stay_id = f.stay_id WHERE s.batch_date = %(d)s",
    "reviews": "SELECT count(*), 0 FROM dwh.fact_review f JOIN stg.reviews s ON s.review_id = f.review_id "
               "WHERE s.batch_date = %(d)s",
}


@dataclass
class Spec:
    name: str
    stg: str
    key_cols: tuple
    parse: Callable
    checks: list
    amount: Callable
    amount_basis: str
    stg_cols: list
    int_cols: list
    upserts: list
    allow_empty: bool = False


SPECS = {s.name: s for s in [
    Spec("bookings", "bookings", ("booking_id",), parse_bookings, BOOKING_CHECKS, _amt_bookings, "total_amount_inr",
         ["booking_id", "property_id", "room_type_code", "guest_id", "guest_name", "guest_email", "guest_phone", "guest_key",
          "booking_ts", "booking_date", "check_in_date", "check_out_date", "nights", "num_guests", "currency",
          "rate_per_night", "total_amount", "fx_rate", "amount_inr", "rate_inr", "channel", "status", "updated_at"],
         ["nights", "num_guests"], [GUEST_SQL, XREF_SQL, BOOKING_SQL]),
    Spec("room_inventory", "room_inventory", ("property_id", "room_type_label", "inventory_date"), parse_inventory,
         INVENTORY_CHECKS, _amt_inventory, "available_rooms",
         ["property_id", "room_type_code", "inventory_date", "total_rooms", "available_rooms", "base_rate", "currency",
          "fx_rate", "base_rate_inr", "updated_at"], ["total_rooms", "available_rooms"], [INVENTORY_SQL]),
    Spec("guest_stays", "guest_stays", ("stay_id",), parse_stays, STAY_CHECKS, _amt_stays, "amount_charged_inr",
         ["stay_id", "booking_id", "property_id", "room_type_code", "room_number", "check_in_date", "check_out_date",
          "nights", "currency", "amount_charged", "fx_rate", "amount_inr", "updated_at"], ["nights"], [STAY_SQL],
         allow_empty=True),
    Spec("reviews", "reviews", ("review_id",), parse_reviews, REVIEW_CHECKS, _amt_reviews, "n/a (row count only)",
         ["review_id", "booking_id", "property_id", "rating", "review_text", "review_date", "updated_at"], ["rating"],
         [REVIEW_SQL], allow_empty=True),
]}
ORDER = ["bookings", "room_inventory", "guest_stays", "reviews"]   # bookings first: stays/reviews reference them
