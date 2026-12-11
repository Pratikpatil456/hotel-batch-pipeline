"""Hotel Batch Data Pipeline - nightly incremental load, retries, failure alerts and a backfill mode.

  check_sources -> load_bookings -> [load_room_inventory, load_guest_stays, load_reviews] -> reconcile

* Scheduled run (01:30 IST): processes every date after the watermark up to the run's logical date.
* Backfill mode: trigger the DAG manually with config {"start_date": "2026-10-05", "end_date": "2026-10-12"}.
* Every date is idempotent, so a failed or cleared task can simply be re-run.
"""
from datetime import date, timedelta

import pendulum
from airflow.decorators import dag, task
from airflow.models.baseoperator import chain
from airflow.models.param import Param

from pipeline import engine, extract, notify

DEFAULT_ARGS = {
    "owner": "data-engineering",
    "retries": 3,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=30),
    "execution_timeout": timedelta(minutes=30),          # the nightly window
    "on_failure_callback": notify.airflow_failure_callback,
}


def _load_task(entity):
    @task(task_id=f"load_{entity}", max_active_tis_per_dag=1)   # dates are loaded one at a time
    def _load(d: str):
        return engine.process_entity(entity, date.fromisoformat(d))
    return _load


@dag(
    dag_id="hotel_batch_nightly",
    schedule="30 1 * * *",
    start_date=pendulum.datetime(2026, 10, 1, tz="Asia/Kolkata"),
    catchup=False,
    max_active_runs=1,
    default_args=DEFAULT_ARGS,
    params={"start_date": Param(None, type=["null", "string"], description="Backfill mode: first date YYYY-MM-DD"),
            "end_date": Param(None, type=["null", "string"], description="Backfill mode: last date YYYY-MM-DD")},
    tags=["hotel", "etl"],
    doc_md=__doc__,
)
def hotel_batch_nightly():
    @task
    def plan(ds=None, params=None):
        p = params or {}
        if p.get("start_date") and p.get("end_date"):
            dates = engine.plan_dates(date.fromisoformat(p["end_date"]), date.fromisoformat(p["start_date"]))
        else:
            dates = engine.plan_dates(date.fromisoformat(ds))
        return [d.isoformat() for d in dates]

    @task(max_active_tis_per_dag=1)
    def check_sources(d: str):
        extract.check_sources(date.fromisoformat(d))

    @task
    def reconcile(dates: list):
        for d in sorted(dates):                           # in order, so the watermark only moves forward
            engine.reconcile(date.fromisoformat(d))

    dates = plan()
    chain(check_sources.expand(d=dates),
          _load_task("bookings").expand(d=dates),
          [_load_task(e).expand(d=dates) for e in ("room_inventory", "guest_stays", "reviews")],
          reconcile(dates))


hotel_batch_nightly()
