#!/usr/bin/env python3
"""Stretch test: winter-holiday / long-weekend surge at 5x normal booking volume.
Loads 14 normal days (warm-up) then 7 surge days, checks every day finishes inside the 30-minute window,
then re-runs the peak day with different COPY batch sizes (safe: every day is re-runnable).
Usage:  python -m tools.benchmark      -> writes docs/benchmark_results.md"""
import logging
import os
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import psycopg2

from pipeline import config, engine, entities, seed
from tools import generate_data, mock_api

ROOT = Path(__file__).resolve().parents[1]
WINDOW_S = 30 * 60
START, DAYS = date(2026, 12, 10), 21
SURGE = (date(2026, 12, 24), date(2026, 12, 30))


def main():
    logging.getLogger("hotel_pipeline").setLevel(logging.CRITICAL)
    base = os.getenv("WAREHOUSE_DSN", "postgresql://postgres:postgres@localhost:5432/hotel_dw").rsplit("/", 1)[0]
    conn = psycopg2.connect(base + "/postgres")
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DROP DATABASE IF EXISTS hotel_dw_bench")
    cur.execute("CREATE DATABASE hotel_dw_bench")
    conn.close()
    data = ROOT / "data_bench"
    config.DSN, config.DATA_DIR = base + "/hotel_dw_bench", data
    gen = generate_data.generate(data, START, DAYS, 5200, multiplier=5, surge_start=SURGE[0], surge_end=SURGE[1], write_ref=False)
    srv = mock_api.make_server(data / "api" / "reviews.jsonl", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    config.REVIEWS_API_URL = f"http://127.0.0.1:{srv.server_address[1]}"
    seed.init_db(drop=True)

    days = []
    for k in range(DAYS):
        d = START + timedelta(days=k)
        t = time.time()
        stats = engine.run_date(d)
        days.append((d, SURGE[0] <= d <= SURGE[1], sum(s["read"] for s in stats), round(time.time() - t, 1)))
        print(days[-1], flush=True)
    normal = [x for x in days if not x[1]][-1]
    peak = max((x for x in days if x[1]), key=lambda x: x[2])

    sweep = []
    for bs in (1000, 5000, 20000, 50000, 100000):
        best = 1e9
        for _ in range(2):
            t = time.time()
            for e in entities.ORDER:
                engine.process_entity(e, peak[0], bs)
            best = min(best, time.time() - t)
        sweep.append((bs, round(best, 2)))
        print("batch", bs, round(best, 2), flush=True)

    worst = max(x[3] for x in days)
    md = ["# Surge benchmark (winter holiday / long weekend at 5x volume)", "",
          f"Data set: {gen['total']:,} source rows over {DAYS} days ({gen['bookings']:,} bookings, {gen['guest_stays']:,} stays, "
          f"{gen['reviews']:,} reviews, {gen['room_inventory']:,} inventory rows). Days {SURGE[0]} to {SURGE[1]} use 5x booking volume; "
          "the 14 days before are normal. Single PostgreSQL 16 instance, 1 CPU core, 3 GB RAM, pipeline running on the same machine.", "",
          "## Full nightly run per day (extract, quality checks, stage, upsert, reconcile)", "",
          "| Date | Type | Source rows | Seconds |", "|---|---|---|---|"]
    md += [f"| {d} | {'SURGE 5x' if s else 'normal'} | {r:,} | {sec} |" for d, s, r, sec in days]
    md += ["", f"Normal day: {normal[2]:,} rows in {normal[3]} s. Peak surge day {peak[0]}: {peak[2]:,} rows in {peak[3]} s. "
           f"Slowest day overall: {worst} s against a {WINDOW_S} s (30 minute) window = {worst / WINDOW_S * 100:.1f}% of the window.",
           "", f"Result: {'PASS - every day fits the 30 minute window' if worst < WINDOW_S else 'FAIL'}.", "",
           f"## COPY batch size on the peak day ({peak[0]}, all four feeds, best of 2 re-runs)", "",
           "| Rows per COPY chunk | Seconds |", "|---|---|"] + [f"| {b:,} | {s} |" for b, s in sweep]
    (ROOT / "docs" / "benchmark_results.md").write_text("\n".join(md) + "\n")
    print("\n".join(md[-12:]))
    srv.shutdown()


if __name__ == "__main__":
    main()
