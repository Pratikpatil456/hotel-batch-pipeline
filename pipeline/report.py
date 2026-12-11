"""Success-criteria verification and the generated data-quality report."""
from datetime import datetime

from . import config, db

FACT_KEYS = [("fact_booking", "booking_id"), ("fact_guest_stay", "stay_id"), ("fact_review", "review_id"),
             ("fact_room_inventory", "property_sk, room_type_sk, inventory_date"), ("dim_guest", "guest_key")]


def verify():
    out = {"duplicates": {}}
    with db.txn() as cur:
        for t, k in FACT_KEYS:
            cur.execute(f"SELECT count(*) FROM (SELECT {k} FROM dwh.{t} GROUP BY {k} HAVING count(*) > 1) x")
            out["duplicates"][t] = cur.fetchone()[0]
        cur.execute("SELECT COALESCE(max(GREATEST(row_diff_pct, amount_diff_pct)), 0), "
                    "count(*) FILTER (WHERE status <> 'OK'), count(*) FROM ops.reconciliation")
        out["max_recon_diff_pct"], out["recon_mismatches"], out["recon_checks"] = cur.fetchone()
        cur.execute("SELECT count(*) FILTER (WHERE status <> 'PASS'), "
                    "count(*) FILTER (WHERE status <> 'PASS' AND NOT EXISTS (SELECT 1 FROM ops.alert_log a WHERE a.batch_date = r.batch_date "
                    "AND a.subject = 'DQ ' || CASE WHEN r.status = 'FAIL' THEN 'failure' ELSE 'warning' END || ': ' || r.entity || '/' || r.check_name)) "
                    "FROM ops.dq_result r")
        out["dq_issues"], out["dq_unalerted"] = cur.fetchone()
        cur.execute("SELECT count(*) FROM ops.run_log WHERE status <> 'SUCCESS'")
        out["failed_runs"] = cur.fetchone()[0]
    out["max_recon_diff_pct"] = float(out["max_recon_diff_pct"])
    out["passed"] = (sum(out["duplicates"].values()) == 0 and out["max_recon_diff_pct"] < config.RECON_TOLERANCE_PCT
                     and out["recon_mismatches"] == 0 and out["dq_unalerted"] == 0)
    return out


def _md(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(lines)


def write_report(path=None):
    path = path or config.DOCS_DIR / "data_quality_report.md"
    v = verify()
    with db.txn() as cur:
        cur.execute("SELECT min(batch_date), max(batch_date), count(DISTINCT batch_date) FROM ops.run_log")
        d0, d1, nd = cur.fetchone()
        cur.execute("SELECT entity, sum(rows_read), sum(rows_staged), sum(rows_quarantined), "
                    "round(100.0 * sum(rows_quarantined) / NULLIF(sum(rows_read), 0), 2), round(avg(duration_s), 2), max(runs) "
                    "FROM ops.run_log GROUP BY entity ORDER BY entity")
        load = cur.fetchall()
        cur.execute("SELECT entity, check_type, check_name, sum(total_rows), sum(failed_rows), "
                    "count(*) FILTER (WHERE status <> 'PASS'), count(*) FROM ops.dq_result "
                    "GROUP BY entity, check_type, check_name ORDER BY entity, min(CASE check_type WHEN 'row_count' THEN 0 WHEN 'null_key' THEN 1 "
                    "WHEN 'referential' THEN 2 WHEN 'duplicate' THEN 3 ELSE 4 END), check_name")
        checks = cur.fetchall()
        cur.execute("SELECT entity, reason_code, count(*), round(sum(amount), 2) FROM ops.quarantine GROUP BY 1, 2 ORDER BY 1, 3 DESC")
        quar = cur.fetchall()
        cur.execute("SELECT entity, count(*), sum(src_rows), sum(wh_rows), max(row_diff_pct), max(amount_diff_pct), "
                    "count(*) FILTER (WHERE status <> 'OK') FROM ops.reconciliation GROUP BY entity ORDER BY entity")
        rec = cur.fetchall()
        cur.execute("SELECT (SELECT count(*) FROM dwh.guest_xref), (SELECT count(*) FROM dwh.dim_guest)")
        xref, guests = cur.fetchone()
        cur.execute("SELECT severity, count(*) FROM ops.alert_log GROUP BY 1 ORDER BY 1")
        alerts = cur.fetchall()
        cur.execute("SELECT (SELECT count(*) FROM dwh.fact_booking), (SELECT count(*) FROM dwh.fact_guest_stay), "
                    "(SELECT count(*) FROM dwh.fact_review), (SELECT count(*) FROM dwh.fact_room_inventory)")
        fcount = cur.fetchone()
    ok = lambda b: "PASS" if b else "FAIL"
    md = [f"# Data Quality Report", "", f"Generated {datetime.now():%Y-%m-%d %H:%M} from the ops tables. "
          f"Batch dates {d0} to {d1} ({nd} days).", "", "## 1. Success criteria", "",
          _md(["Criterion", "Result", "Status"], [
              ["Duplicate facts (keys appearing more than once, all fact tables + dim_guest)", sum(v["duplicates"].values()), ok(sum(v["duplicates"].values()) == 0)],
              [f"Largest daily reconciliation difference (limit {config.RECON_TOLERANCE_PCT}%)", f"{v['max_recon_diff_pct']:.4f}%", ok(v["max_recon_diff_pct"] < config.RECON_TOLERANCE_PCT)],
              ["Reconciliation checks that did not match", f"{v['recon_mismatches']} of {v['recon_checks']}", ok(v["recon_mismatches"] == 0)],
              ["Quality failures/warnings without a matching alert", f"{v['dq_unalerted']} of {v['dq_issues']}", ok(v["dq_unalerted"] == 0)],
              ["Failed loads left in run_log", v["failed_runs"], ok(v["failed_runs"] == 0)]]),
          "", "## 2. Load summary per feed", "",
          _md(["Feed", "Rows read", "Loaded", "Quarantined", "Quarantine %", "Avg load s/day", "Max runs of one day"], load),
          "", f"Warehouse rows: bookings {fcount[0]:,}, stays {fcount[1]:,}, reviews {fcount[2]:,}, inventory {fcount[3]:,}.",
          "", "## 3. Checks (summed over all days)", "",
          _md(["Feed", "Type", "Check", "Rows tested", "Rows failed", "Days with issue", "Days"], checks),
          "", "## 4. Quarantine by reason code", "",
          _md(["Feed", "Reason", "Rows", "Amount (INR / units)"], quar),
          "", "## 5. Reconciliation (source vs warehouse + quarantine)", "",
          _md(["Feed", "Days", "Source rows", "Warehouse + quarantine rows", "Max row diff %", "Max amount diff %", "Mismatches"], rec),
          "", "## 6. Duplicate guest profiles", "",
          f"{xref:,} distinct source guest ids were resolved to {guests:,} real guests ({xref - guests:,} duplicate profiles merged).",
          "", "## 7. Alerts raised", "", _md(["Severity", "Count"], alerts) if alerts else "No alerts.", ""]
    path.write_text("\n".join(md))
    return v
