"""Command line entry point:  python -m pipeline.run <command>"""
import argparse
import json
import logging
from datetime import date

from . import engine, report, seed


def _d(s):
    return date.fromisoformat(s)


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m pipeline.run")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db").add_argument("--drop", action="store_true")
    for name in ("run", "incremental", "reconcile"):
        sub.add_parser(name).add_argument("--date", required=True)
    b = sub.add_parser("backfill")
    b.add_argument("--start", required=True)
    b.add_argument("--end", required=True)
    sub.add_parser("report").add_argument("--out")
    sub.add_parser("verify")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if a.cmd == "init-db":
        seed.init_db(a.drop)
    elif a.cmd == "run":
        print(json.dumps(engine.run_date(_d(a.date)), default=str))
    elif a.cmd == "incremental":
        for d in engine.plan_dates(_d(a.date)):
            print(json.dumps(engine.run_date(d), default=str))
    elif a.cmd == "backfill":
        for d in engine.daterange(_d(a.start), _d(a.end)):
            print(json.dumps(engine.run_date(d), default=str))
    elif a.cmd == "reconcile":
        print(engine.reconcile(_d(a.date)))
    elif a.cmd == "report":
        from pathlib import Path
        print(json.dumps(report.write_report(Path(a.out) if a.out else None), default=str))
    elif a.cmd == "verify":
        print(json.dumps(report.verify(), indent=2, default=str))


if __name__ == "__main__":
    main()
