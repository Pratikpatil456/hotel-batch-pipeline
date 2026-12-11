"""Alerting: every alert is logged, stored in ops.alert_log and (optionally) posted to a webhook."""
import logging

import psycopg2
import requests

from . import config

log = logging.getLogger("hotel_pipeline")


def alert(severity, subject, message="", batch_date=None):
    getattr(log, "error" if severity == "ERROR" else "warning")("ALERT [%s] %s | %s", severity, subject, message)
    try:  # own connection + autocommit so the alert survives even if the caller's transaction rolls back
        conn = psycopg2.connect(config.DSN)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("INSERT INTO ops.alert_log (severity, batch_date, subject, message) VALUES (%s,%s,%s,%s)",
                        (severity, batch_date, subject, (message or "")[:2000]))
        conn.close()
    except Exception:
        log.exception("could not write ops.alert_log")
    if config.ALERT_WEBHOOK_URL:
        try:
            requests.post(config.ALERT_WEBHOOK_URL, json={"text": f"[{severity}] {subject}\n{message}"}, timeout=5)
        except Exception:
            log.exception("webhook post failed")


def airflow_failure_callback(context):
    """Used as on_failure_callback in the DAG (runs after the last retry fails)."""
    ti = context["task_instance"]
    alert("ERROR", f"Airflow task failed: {ti.dag_id}.{ti.task_id}",
          f"run_id={context.get('run_id')} map_index={ti.map_index} try={ti.try_number} error={context.get('exception')}")
