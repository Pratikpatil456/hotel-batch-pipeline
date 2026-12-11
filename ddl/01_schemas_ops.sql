-- Schemas: stg = staging, dwh = star schema, ops = run metadata / quality / alerts
CREATE SCHEMA IF NOT EXISTS stg;
CREATE SCHEMA IF NOT EXISTS dwh;
CREATE SCHEMA IF NOT EXISTS ops;

-- Last date that was loaded AND reconciled without a gap (one row per entity)
CREATE TABLE IF NOT EXISTS ops.watermark (
    entity          text PRIMARY KEY,
    last_batch_date date NOT NULL,
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ops.run_log (
    batch_date       date NOT NULL,
    entity           text NOT NULL,
    status           text NOT NULL,              -- SUCCESS | FAILED
    rows_read        int,
    rows_staged      int,
    rows_quarantined int,
    rows_upserted    int,
    duration_s       numeric(10,2),
    runs             int NOT NULL DEFAULT 1,     -- how many times this day was (re)run
    error            text,
    started_at       timestamptz DEFAULT now(),
    finished_at      timestamptz,
    PRIMARY KEY (batch_date, entity)
);

CREATE TABLE IF NOT EXISTS ops.quarantine (
    id             bigserial PRIMARY KEY,
    batch_date     date NOT NULL,
    entity         text NOT NULL,
    reason_code    text NOT NULL,
    row_key        text,
    amount         numeric,                      -- reconciliation measure of the rejected row
    payload        jsonb,                        -- the original source row
    quarantined_at timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_quarantine_batch ON ops.quarantine (batch_date, entity, reason_code);

CREATE TABLE IF NOT EXISTS ops.dq_result (
    batch_date  date NOT NULL,
    entity      text NOT NULL,
    check_type  text NOT NULL,   -- row_count | null_key | duplicate | referential | range
    check_name  text NOT NULL,
    status      text NOT NULL,   -- PASS | FAIL | WARN
    failed_rows int  NOT NULL,
    total_rows  int  NOT NULL,
    detail      text,
    PRIMARY KEY (batch_date, entity, check_name)
);

CREATE TABLE IF NOT EXISTS ops.reconciliation (
    batch_date      date NOT NULL,
    entity          text NOT NULL,
    src_rows        int NOT NULL,
    wh_rows         int NOT NULL,        -- loaded rows + quarantined rows
    quarantined     int NOT NULL,
    row_diff_pct    numeric(12,4) NOT NULL,
    amount_basis    text NOT NULL,
    src_amount      numeric(20,2) NOT NULL,
    wh_amount       numeric(20,2) NOT NULL,
    amount_diff_pct numeric(12,4) NOT NULL,
    status          text NOT NULL,       -- OK | MISMATCH
    checked_at      timestamptz DEFAULT now(),
    PRIMARY KEY (batch_date, entity)
);

CREATE TABLE IF NOT EXISTS ops.alert_log (
    id         bigserial PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    severity   text NOT NULL,
    batch_date date,
    subject    text NOT NULL,
    message    text
);
