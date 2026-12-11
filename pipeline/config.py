"""Central settings. Every value can be overridden with an environment variable."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DSN = os.getenv("WAREHOUSE_DSN", "postgresql://postgres:postgres@localhost:5432/hotel_dw")
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
REF_DIR = ROOT / "ref"
DDL_DIR = ROOT / "ddl"
DOCS_DIR = ROOT / "docs"
REVIEWS_API_URL = os.getenv("REVIEWS_API_URL", "http://localhost:8000")
BATCH_SIZE = int(os.getenv("BATCH_SIZE", "50000"))                  # rows per COPY chunk
RECON_TOLERANCE_PCT = float(os.getenv("RECON_TOLERANCE_PCT", "0.1"))  # success criterion: < 0.1 %
STAGE_RETENTION_DAYS = int(os.getenv("STAGE_RETENTION_DAYS", "14"))
API_RETRY_BASE_S = float(os.getenv("API_RETRY_BASE_S", "1.0"))
ALERT_WEBHOOK_URL = os.getenv("ALERT_WEBHOOK_URL", "")              # optional Slack/Teams style webhook
