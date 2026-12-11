"""Data-quality engine. Checks run in a fixed order; a row is quarantined for the FIRST check it fails,
so every source row ends up in exactly one place (loaded or quarantined)."""
import pandas as pd


def run_checks(df, checks, ctx):
    reason = pd.Series("", index=df.index, dtype=object)
    results = []
    for check_type, name, fn in checks:
        alive = reason == ""
        fail = fn(df, alive, ctx).astype(bool) & alive
        reason[fail] = name
        results.append({"check_type": check_type, "check_name": name, "total_rows": int(alive.sum()),
                        "failed_rows": int(fail.sum()), "status": "FAIL" if fail.any() else "PASS", "detail": ""})
    return reason, results
