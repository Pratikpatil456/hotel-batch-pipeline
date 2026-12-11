"""Small database helpers: one transaction per unit of work, fast COPY loading."""
import contextlib
import io
from pathlib import Path

import pandas as pd
import psycopg2

from . import config

TS_SUFFIX = ("_ts", "updated_at")


@contextlib.contextmanager
def txn():
    """One connection, one transaction: commit on success, roll back on any error."""
    conn = psycopg2.connect(config.DSN)
    try:
        with conn:
            with conn.cursor() as cur:
                yield cur
    finally:
        conn.close()


def run_script(path):
    with txn() as cur:
        cur.execute(Path(path).read_text())


def copy_df(cur, df, table, cols, int_cols=(), batch_size=None):
    """Bulk-load a DataFrame with COPY, in chunks of batch_size rows."""
    batch_size = batch_size or config.BATCH_SIZE
    out = df[cols].copy()
    for c in cols:
        if pd.api.types.is_datetime64_any_dtype(out[c]):
            out[c] = out[c].dt.strftime("%Y-%m-%d %H:%M:%S" if c.endswith(TS_SUFFIX) else "%Y-%m-%d")
    for c in int_cols:
        out[c] = out[c].astype("Int64")
    sql = f"COPY {table} ({','.join(cols)}) FROM STDIN WITH (FORMAT csv, NULL '')"
    for i in range(0, len(out), batch_size):
        buf = io.StringIO()
        out.iloc[i:i + batch_size].to_csv(buf, index=False, header=False)
        buf.seek(0)
        cur.copy_expert(sql, buf)
    return len(out)
