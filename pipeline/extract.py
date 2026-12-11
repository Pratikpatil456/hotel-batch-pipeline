"""Extract: daily CSV files + the paginated reviews API. Everything is returned as raw strings."""
import time
from datetime import timedelta

import pandas as pd
import requests

from . import config

REVIEW_COLS = ["review_id", "booking_id", "property_id", "guest_id", "rating", "review_text", "review_date", "updated_at"]
FILE_ENTITIES = ("bookings", "room_inventory", "guest_stays")


def source_path(entity, d):
    return config.DATA_DIR / "raw" / f"{d:%Y-%m-%d}" / f"{entity}.csv"


def _get(url, params, tries=4):
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(url, params=params, timeout=30)
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if attempt == tries:
                raise
            time.sleep(config.API_RETRY_BASE_S * 2 ** (attempt - 1))  # exponential back-off


def _window(d):
    return f"{d:%Y-%m-%d} 00:00:00", f"{d + timedelta(days=1):%Y-%m-%d} 00:00:00"


def fetch_reviews(d):
    """Incremental API extract: every review created or edited during day d (updated_at window)."""
    since, before = _window(d)
    rows, page = [], 1
    while True:
        data = _get(f"{config.REVIEWS_API_URL}/reviews",
                    {"updated_since": since, "updated_before": before, "page": page, "page_size": 1000})
        rows += data["results"]
        if page >= data["total_pages"]:
            break
        page += 1
    return pd.DataFrame(rows, columns=REVIEW_COLS).fillna("").astype(str)


def read_entity(entity, d):
    if entity == "reviews":
        return fetch_reviews(d)
    path = source_path(entity, d)
    if not path.exists():
        raise FileNotFoundError(f"source file missing: {path}")
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def check_sources(d):
    """Cheap pre-flight check used as the first DAG task: files exist and the API answers."""
    missing = [str(source_path(e, d)) for e in FILE_ENTITIES if not source_path(e, d).exists()]
    if missing:
        raise FileNotFoundError("missing source files: " + ", ".join(missing))
    since, before = _window(d)
    _get(f"{config.REVIEWS_API_URL}/reviews", {"updated_since": since, "updated_before": before, "page": 1, "page_size": 1})
