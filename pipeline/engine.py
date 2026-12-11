"""Orchestration-independent core: process one feed for one day, reconcile, advance the watermark."""
import json
import logging
import time
from datetime import timedelta

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from . import config, db, entities, extract, notify, quality

log = logging.getLogger("hotel_pipeline")


class ReconciliationError(Exception):
    pass


class Ctx:
    """Reference data loaded once per unit of work (properties, room-type map, FX rates)."""

    def __init__(self, cur):
        self.cur = cur
        cur.execute("SELECT property_id FROM dwh.dim_property")
        self.properties = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT property_id, label_norm, room_type_code FROM dwh.ref_room_type_map")
        self.room_map = {(a, b): c for a, b, c in cur.fetchall()}
        cur.execute("SELECT rate_date, usd_inr FROM dwh.ref_fx_rate ORDER BY 1")
        rows = cur.fetchall()
        s = pd.Series([float(r[1]) for r in rows], index=pd.to_datetime([r[0] for r in rows]))
        self.fx = s.reindex(pd.date_range(s.index.min(), s.index.max())).ffill()

    def existing_bookings(self, ids):
        self.cur.execute("SELECT booking_id FROM dwh.fact_booking WHERE booking_id = ANY(%s)", (ids,))
        return {r[0] for r in self.cur.fetchall()}


def _volume_check(cur, name, d, n_read, allow_empty):
    cur.execute("SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY rows_read) FROM (SELECT rows_read FROM ops.run_log "
                "WHERE entity = %s AND batch_date < %s AND status = 'SUCCESS' ORDER BY batch_date DESC LIMIT 7) t", (name, d))
    med = cur.fetchone()[0]
    status, detail = "PASS", ""
    if n_read == 0:
        if not allow_empty:
            raise ValueError(f"{name}: source feed is empty")
        status, detail = "WARN", "empty feed"
    elif med is not None and n_read < 0.5 * float(med):
        status, detail = "WARN", f"{n_read} rows vs 7-day median {float(med):.0f}"
    return {"check_type": "row_count", "check_name": "ROW_VOLUME", "total_rows": n_read, "failed_rows": 0,
            "status": status, "detail": detail}


def _record_failure(name, d, err):
    try:
        conn = psycopg2.connect(config.DSN)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("INSERT INTO ops.run_log (batch_date, entity, status, error, finished_at) VALUES (%s,%s,'FAILED',%s,now()) "
                        "ON CONFLICT (batch_date, entity) DO UPDATE SET status='FAILED', error=EXCLUDED.error, "
                        "runs = ops.run_log.runs + 1, finished_at = now()", (d, name, str(err)[:500]))
        conn.close()
    except Exception:
        log.exception("could not record failure")
    notify.alert("ERROR", f"Load failed: {name}", repr(err), d)


def process_entity(name, d, batch_size=None):
    """Extract -> parse -> quality checks -> stage -> quarantine -> upsert, in ONE transaction.
    Safe to run any number of times for the same day."""
    spec = entities.SPECS[name]
    t0 = time.time()
    try:
        raw = extract.read_entity(name, d)
        n_read = len(raw)
        with db.txn() as cur:
            ctx = Ctx(cur)
            cur.execute(f"DELETE FROM stg.{spec.stg} WHERE batch_date = %s", (d,))           # replay-safe
            cur.execute("DELETE FROM ops.quarantine WHERE batch_date = %s AND entity = %s", (d, name))
            cur.execute("DELETE FROM ops.dq_result WHERE batch_date = %s AND entity = %s", (d, name))
            results = [_volume_check(cur, name, d, n_read, spec.allow_empty)]
            n_good = n_bad = n_up = 0
            if n_read:
                df = spec.parse(raw, ctx)
                reason, res = quality.run_checks(df, spec.checks, ctx)
                good, bad = df[reason == ""], reason[reason != ""]
                n_good, n_bad = len(good), len(bad)
                lost = n_read - n_good - n_bad
                results += res + [{"check_type": "row_count", "check_name": "ROW_COUNT", "total_rows": n_read,
                                   "failed_rows": lost, "status": "FAIL" if lost else "PASS",
                                   "detail": "rows read = staged + quarantined"}]
                if lost:
                    raise ValueError(f"{name}: {lost} rows unaccounted for")
                db.copy_df(cur, good.assign(batch_date=d), f"stg.{spec.stg}", ["batch_date"] + spec.stg_cols,
                           spec.int_cols, batch_size)
                if n_bad:
                    keys = raw.loc[bad.index, list(spec.key_cols)].apply(lambda r: "|".join(r), axis=1)
                    payload = raw.loc[bad.index].apply(lambda r: json.dumps(r.to_dict()), axis=1)
                    amt = df.loc[bad.index, "_amount"].fillna(0)
                    execute_values(cur, "INSERT INTO ops.quarantine (batch_date, entity, reason_code, row_key, amount, payload) VALUES %s",
                                   [(d, name, bad[i], keys[i], float(amt[i]), payload[i]) for i in bad.index],
                                   template="(%s,%s,%s,%s,%s,%s::jsonb)")
                for sql in spec.upserts:
                    cur.execute(sql, {"d": d})
                n_up = cur.rowcount                       # rows inserted/updated in the fact table
            execute_values(cur, "INSERT INTO ops.dq_result (batch_date, entity, check_type, check_name, status, failed_rows, total_rows, detail) VALUES %s",
                           [(d, name, r["check_type"], r["check_name"], r["status"], r["failed_rows"], r["total_rows"], r["detail"]) for r in results])
            dur = round(time.time() - t0, 2)
            cur.execute("INSERT INTO ops.run_log (batch_date, entity, status, rows_read, rows_staged, rows_quarantined, rows_upserted, duration_s, finished_at) "
                        "VALUES (%s,%s,'SUCCESS',%s,%s,%s,%s,%s,now()) ON CONFLICT (batch_date, entity) DO UPDATE SET "
                        "status='SUCCESS', rows_read=EXCLUDED.rows_read, rows_staged=EXCLUDED.rows_staged, "
                        "rows_quarantined=EXCLUDED.rows_quarantined, rows_upserted=EXCLUDED.rows_upserted, "
                        "duration_s=EXCLUDED.duration_s, error=NULL, finished_at=now(), runs = ops.run_log.runs + 1",
                        (d, name, n_read, n_good, n_bad, n_up, dur))
    except Exception as e:
        _record_failure(name, d, e)
        raise
    for r in results:                                     # alert on every quality failure/warning (after commit)
        if r["status"] != "PASS":
            kind = "failure" if r["status"] == "FAIL" else "warning"
            notify.alert("WARN", f"DQ {kind}: {name}/{r['check_name']}",
                         f"{r['failed_rows']} of {r['total_rows']} rows. {r['detail']}".strip(), d)
    return {"entity": name, "date": str(d), "read": n_read, "staged": n_good, "quarantined": n_bad,
            "upserted": n_up, "seconds": dur}


def reconcile(d):
    """Compare independent source totals with warehouse + quarantine totals. Passing advances the watermark."""
    bad = []
    with db.txn() as cur:
        ctx = Ctx(cur)
        for name in entities.ORDER:
            spec = entities.SPECS[name]
            src = extract.read_entity(name, d)            # fresh read straight from the source
            src_rows = len(src)
            src_amt = float(spec.amount(entities.clean(src), ctx).fillna(0).sum()) if src_rows else 0.0
            cur.execute(entities.RECON[name], {"d": d})
            wh_rows, wh_amt = cur.fetchone()
            cur.execute("SELECT count(*), COALESCE(sum(amount), 0) FROM ops.quarantine WHERE batch_date = %s AND entity = %s", (d, name))
            q_rows, q_amt = cur.fetchone()
            wh_rows += q_rows
            wh_amt = float(wh_amt) + float(q_amt)
            row_diff = abs(src_rows - wh_rows) / max(src_rows, 1) * 100
            amt_diff = abs(src_amt - wh_amt) / abs(src_amt) * 100 if src_amt else (0.0 if wh_amt == 0 else 100.0)
            ok = row_diff < config.RECON_TOLERANCE_PCT and amt_diff < config.RECON_TOLERANCE_PCT
            if not ok:
                bad.append(f"{name}: rows {src_rows} vs {wh_rows}, amount {src_amt:.2f} vs {wh_amt:.2f}")
            cur.execute("INSERT INTO ops.reconciliation (batch_date, entity, src_rows, wh_rows, quarantined, row_diff_pct, amount_basis, "
                        "src_amount, wh_amount, amount_diff_pct, status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "ON CONFLICT (batch_date, entity) DO UPDATE SET src_rows=EXCLUDED.src_rows, wh_rows=EXCLUDED.wh_rows, "
                        "quarantined=EXCLUDED.quarantined, row_diff_pct=EXCLUDED.row_diff_pct, src_amount=EXCLUDED.src_amount, "
                        "wh_amount=EXCLUDED.wh_amount, amount_diff_pct=EXCLUDED.amount_diff_pct, status=EXCLUDED.status, checked_at=now()",
                        (d, name, src_rows, wh_rows, q_rows, round(row_diff, 4), spec.amount_basis, round(src_amt, 2),
                         round(wh_amt, 2), round(amt_diff, 4), "OK" if ok else "MISMATCH"))
        if not bad:
            for name in entities.ORDER:                   # advance only if contiguous (no gap before d)
                cur.execute("INSERT INTO ops.watermark (entity, last_batch_date) VALUES (%(e)s, %(d)s) "
                            "ON CONFLICT (entity) DO UPDATE SET last_batch_date = EXCLUDED.last_batch_date, updated_at = now() "
                            "WHERE EXCLUDED.last_batch_date > ops.watermark.last_batch_date "
                            "AND EXCLUDED.last_batch_date <= ops.watermark.last_batch_date + 1", {"e": name, "d": d})
            for name in entities.ORDER:
                cur.execute(f"DELETE FROM stg.{entities.SPECS[name].stg} WHERE batch_date < %s", (d - timedelta(days=config.STAGE_RETENTION_DAYS),))
    if bad:
        notify.alert("ERROR", "Reconciliation mismatch", "; ".join(bad), d)
        raise ReconciliationError(f"{d}: " + "; ".join(bad))
    return True


def get_watermark():
    with db.txn() as cur:
        cur.execute("SELECT min(last_batch_date) FROM ops.watermark HAVING count(*) = %s", (len(entities.ORDER),))
        row = cur.fetchone()
    return row[0] if row else None


def daterange(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def plan_dates(end, start=None):
    """Explicit range = backfill mode. Otherwise: everything after the watermark up to `end`
    (at least `end` itself, so clearing/re-running a day is always possible)."""
    if start:
        return daterange(start, end)
    wm = get_watermark()
    return daterange(min(wm + timedelta(days=1), end) if wm else end, end)


def run_date(d, batch_size=None):
    stats = [process_entity(n, d, batch_size) for n in entities.ORDER]
    reconcile(d)
    return stats
