"""End-to-end tests against a real PostgreSQL (database hotel_dw_test is created and dropped automatically)."""
import os
import threading
from datetime import date, timedelta

import pandas as pd
import psycopg2
import pytest

from pipeline import config, db, engine, entities, extract, report, seed
from tools import generate_data, mock_api

START, DAYS = date(2026, 10, 1), 8


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("data")
    base = os.getenv("WAREHOUSE_DSN", "postgresql://postgres:postgres@localhost:5432/hotel_dw").rsplit("/", 1)[0]
    conn = psycopg2.connect(base + "/postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DROP DATABASE IF EXISTS hotel_dw_test")
    cur.execute("CREATE DATABASE hotel_dw_test")
    conn.close()
    config.DSN, config.DATA_DIR, config.API_RETRY_BASE_S = base + "/hotel_dw_test", tmp, 0.01
    generate_data.generate(tmp, START, DAYS, bookings_per_day=300, write_ref=False, error_rate=0.15)
    srv = mock_api.make_server(tmp / "api" / "reviews.jsonl", port=0, fail_every=4)   # every 4th call -> HTTP 503
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    config.REVIEWS_API_URL = f"http://127.0.0.1:{srv.server_address[1]}"
    seed.init_db(drop=True)
    for k in range(DAYS):
        engine.run_date(START + timedelta(days=k))
    yield
    srv.shutdown()


def q(sql, args=None):
    with db.txn() as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def test_every_source_row_is_loaded_or_quarantined(env):
    for e in entities.ORDER:
        read, accounted = q("SELECT sum(rows_read), sum(rows_staged) + sum(rows_quarantined) FROM ops.run_log WHERE entity = %s", (e,))[0]
        assert read == accounted


def test_success_criteria(env):
    v = report.verify()
    assert v["passed"], v
    assert sum(v["duplicates"].values()) == 0 and v["max_recon_diff_pct"] < 0.1 and v["dq_unalerted"] == 0


def test_all_quality_check_types_fire(env):
    reasons = {r[0] for r in q("SELECT DISTINCT reason_code FROM ops.quarantine")}
    expected = {"NULL_KEY", "DUP_KEY", "REF_PROPERTY", "REF_ROOM_TYPE", "REF_BOOKING", "RANGE_CURRENCY",
                "RANGE_AMOUNT", "RANGE_DATES", "RANGE_GUESTS", "RANGE_ROOMS", "RANGE_RATING"}
    assert expected <= reasons, expected - reasons


def test_currency_conversion_and_room_type_mapping(env):
    assert q("SELECT count(*) FROM dwh.fact_booking WHERE currency = 'USD'")[0][0] > 0
    assert q("SELECT count(*) FROM dwh.fact_booking WHERE abs(total_amount_inr - total_amount * fx_rate) > 0.01")[0][0] == 0
    assert q("SELECT count(DISTINCT label_norm) FROM dwh.ref_room_type_map")[0][0] > 6      # many labels -> 6 canonical types
    assert q("SELECT count(DISTINCT room_type_sk) FROM dwh.fact_booking")[0][0] == 6


def test_duplicate_guest_profiles_collapse_to_one_guest(env):
    raw = pd.DataFrame([dict(booking_id=f"B{i}", property_id="P01", room_type_label="Deluxe Room", guest_id=gid, guest_name=nm,
                             guest_email=em, guest_phone=ph, booking_ts="2026-10-01 10:00:00", check_in_date="2026-10-02",
                             check_out_date="2026-10-03", num_guests="2", currency="INR", rate_per_night="5000", total_amount="5600",
                             status="CONFIRMED", channel="WEB", updated_at="2026-10-01 10:00:00")
                        for i, (gid, nm, em, ph) in enumerate([("G1", "Rahul Sharma", "rahul.s@gmail.com", "9876543210"),
                                                               ("G900001", "RAHUL  SHARMA", " RAHUL.S@GMAIL.COM", "+91-98765-43210"),
                                                               ("G2", "Other Person", "other@gmail.com", "9000000000")])])
    with db.txn() as cur:
        keys = entities.parse_bookings(raw, engine.Ctx(cur)).guest_key.tolist()
    assert keys[0] == keys[1] != keys[2]


def test_rerun_is_idempotent_and_does_not_roll_back_newer_data(env):
    snap = lambda: q("SELECT (SELECT count(*) FROM dwh.fact_booking), (SELECT sum(total_amount_inr) FROM dwh.fact_booking), "
                     "(SELECT count(*) FROM dwh.fact_booking WHERE status = 'CANCELLED'), (SELECT count(*) FROM dwh.fact_guest_stay), "
                     "(SELECT count(*) FROM dwh.fact_review), (SELECT sum(rating) FROM dwh.fact_review), "
                     "(SELECT count(*) FROM dwh.fact_room_inventory), (SELECT count(*) FROM dwh.dim_guest), (SELECT count(*) FROM ops.quarantine)")
    before = snap()
    assert q("SELECT count(*) FROM dwh.fact_booking WHERE last_batch_date > batch_date")[0][0] > 0   # amendments were applied
    for d in (START + timedelta(days=3), START, START + timedelta(days=DAYS - 1)):                  # replay old and new days
        engine.run_date(d)
    assert snap() == before


def test_api_extract_survives_transient_errors(env):
    assert len(extract.fetch_reviews(START + timedelta(days=DAYS - 1))) > 0


def test_watermark_and_planning(env):
    last = START + timedelta(days=DAYS - 1)
    assert engine.get_watermark() == last
    assert engine.plan_dates(last + timedelta(days=3)) == [last + timedelta(days=i) for i in (1, 2, 3)]   # catch-up after a gap
    assert engine.plan_dates(START) == [START]                                                         # re-run of an old day
    assert len(engine.plan_dates(START + timedelta(days=4), START + timedelta(days=1))) == 4           # explicit backfill range


def test_reconciliation_catches_missing_rows_and_replay_repairs_them(env):
    d = START + timedelta(days=2)
    with db.txn() as cur:
        cur.execute("DELETE FROM dwh.fact_booking WHERE booking_id = (SELECT booking_id FROM stg.bookings WHERE batch_date = %s LIMIT 1)", (d,))
    with pytest.raises(engine.ReconciliationError):
        engine.reconcile(d)
    engine.process_entity("bookings", d)
    assert engine.reconcile(d)


def test_missing_source_file_fails_and_alerts(env):
    with pytest.raises(FileNotFoundError):
        engine.process_entity("bookings", date(2026, 12, 25))
    assert q("SELECT count(*) FROM ops.alert_log WHERE severity = 'ERROR' AND subject = 'Load failed: bookings'")[0][0] == 1
    with db.txn() as cur:
        cur.execute("DELETE FROM ops.run_log WHERE status = 'FAILED'")
