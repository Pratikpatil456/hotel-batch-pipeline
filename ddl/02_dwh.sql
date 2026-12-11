-- ===================== Dimensions =====================
CREATE TABLE IF NOT EXISTS dwh.dim_date (
    date_id         date PRIMARY KEY,
    year            smallint, quarter smallint, month smallint, month_name text, day smallint,
    iso_dow         smallint, day_name text,
    is_weekend      boolean, is_holiday boolean, holiday_name text,
    is_long_weekend boolean,     -- run of 3+ consecutive weekend/holiday days
    is_winter_season boolean     -- 20 Dec - 5 Jan
);

CREATE TABLE IF NOT EXISTS dwh.dim_property (
    property_sk    serial PRIMARY KEY,
    property_id    text NOT NULL UNIQUE,
    name           text NOT NULL,
    city           text, state text,
    star_rating    smallint,
    quote_currency char(3)
);

CREATE TABLE IF NOT EXISTS dwh.dim_room_type (
    room_type_sk   smallserial PRIMARY KEY,
    room_type_code text NOT NULL UNIQUE,
    room_type_name text NOT NULL,
    max_occupancy  smallint
);

-- Property-specific source labels -> canonical room type (fixes "room types renamed across properties")
CREATE TABLE IF NOT EXISTS dwh.ref_room_type_map (
    property_id    text NOT NULL REFERENCES dwh.dim_property (property_id),
    label_norm     text NOT NULL,
    source_label   text NOT NULL,
    room_type_code text NOT NULL REFERENCES dwh.dim_room_type (room_type_code),
    PRIMARY KEY (property_id, label_norm)
);

CREATE TABLE IF NOT EXISTS dwh.ref_fx_rate (
    rate_date date PRIMARY KEY,
    usd_inr   numeric(10,4) NOT NULL
);

-- One row per real guest. guest_key = hash of normalised e-mail (or phone if no e-mail)
CREATE TABLE IF NOT EXISTS dwh.dim_guest (
    guest_sk        bigserial PRIMARY KEY,
    guest_key       text NOT NULL UNIQUE,
    full_name       text, email text, phone text,
    first_seen_date date, last_seen_date date,
    updated_at      timestamp NOT NULL
);

-- Every source guest_id (including duplicate profiles) -> the single guest it belongs to
CREATE TABLE IF NOT EXISTS dwh.guest_xref (
    source_guest_id text PRIMARY KEY,
    guest_sk        bigint NOT NULL REFERENCES dwh.dim_guest (guest_sk)
);

-- ===================== Facts =====================
-- batch_date = first batch that created the row, last_batch_date = batch that last changed it.
-- Hash partitioning keeps the unique key on the business id and keeps each index small.
CREATE TABLE IF NOT EXISTS dwh.fact_booking (
    booking_id         text PRIMARY KEY,
    property_sk        int      NOT NULL REFERENCES dwh.dim_property,
    room_type_sk       smallint NOT NULL REFERENCES dwh.dim_room_type,
    guest_sk           bigint   NOT NULL REFERENCES dwh.dim_guest,
    booking_date       date NOT NULL REFERENCES dwh.dim_date,
    check_in_date      date NOT NULL REFERENCES dwh.dim_date,
    check_out_date     date NOT NULL REFERENCES dwh.dim_date,
    nights             smallint NOT NULL,
    num_guests         smallint NOT NULL,
    channel            text,
    status             text NOT NULL,
    currency           char(3) NOT NULL,
    rate_per_night     numeric(12,2) NOT NULL,
    total_amount       numeric(14,2) NOT NULL,
    fx_rate            numeric(10,4) NOT NULL,
    total_amount_inr   numeric(14,2) NOT NULL,
    rate_per_night_inr numeric(12,2) NOT NULL,
    updated_at         timestamp NOT NULL,
    batch_date         date NOT NULL,
    last_batch_date    date NOT NULL
) PARTITION BY HASH (booking_id);

CREATE TABLE IF NOT EXISTS dwh.fact_guest_stay (
    stay_id            text PRIMARY KEY,
    booking_id         text NOT NULL,
    property_sk        int      NOT NULL REFERENCES dwh.dim_property,
    room_type_sk       smallint NOT NULL REFERENCES dwh.dim_room_type,
    guest_sk           bigint   NOT NULL REFERENCES dwh.dim_guest,
    room_number        text,
    check_in_date      date NOT NULL REFERENCES dwh.dim_date,
    check_out_date     date NOT NULL REFERENCES dwh.dim_date,
    nights             smallint NOT NULL,
    currency           char(3) NOT NULL,
    amount_charged     numeric(14,2) NOT NULL,
    fx_rate            numeric(10,4) NOT NULL,
    amount_charged_inr numeric(14,2) NOT NULL,
    updated_at         timestamp NOT NULL,
    batch_date         date NOT NULL,
    last_batch_date    date NOT NULL
) PARTITION BY HASH (stay_id);

CREATE TABLE IF NOT EXISTS dwh.fact_review (
    review_id       text PRIMARY KEY,
    booking_id      text NOT NULL,
    property_sk     int    NOT NULL REFERENCES dwh.dim_property,
    guest_sk        bigint NOT NULL REFERENCES dwh.dim_guest,
    rating          smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    review_text     text,
    review_date     date NOT NULL REFERENCES dwh.dim_date,
    updated_at      timestamp NOT NULL,
    batch_date      date NOT NULL,
    last_batch_date date NOT NULL
) PARTITION BY HASH (review_id);

-- Daily snapshot, range-partitioned by month so a day's load touches one small partition
CREATE TABLE IF NOT EXISTS dwh.fact_room_inventory (
    property_sk     int      NOT NULL REFERENCES dwh.dim_property,
    room_type_sk    smallint NOT NULL REFERENCES dwh.dim_room_type,
    inventory_date  date     NOT NULL REFERENCES dwh.dim_date,
    total_rooms     smallint NOT NULL,
    available_rooms smallint NOT NULL,
    base_rate       numeric(12,2) NOT NULL,
    currency        char(3) NOT NULL,
    fx_rate         numeric(10,4) NOT NULL,
    base_rate_inr   numeric(12,2) NOT NULL,
    updated_at      timestamp NOT NULL,
    batch_date      date NOT NULL,
    last_batch_date date NOT NULL,
    PRIMARY KEY (property_sk, room_type_sk, inventory_date)
) PARTITION BY RANGE (inventory_date);

DO $$
DECLARE t text; i int; m date;
BEGIN
  FOREACH t IN ARRAY ARRAY['fact_booking', 'fact_guest_stay', 'fact_review'] LOOP
    FOR i IN 0..3 LOOP
      EXECUTE format('CREATE TABLE IF NOT EXISTS dwh.%I PARTITION OF dwh.%I FOR VALUES WITH (MODULUS 4, REMAINDER %s)',
                     t || '_p' || i, t, i);
    END LOOP;
  END LOOP;
  FOR m IN SELECT generate_series('2026-01-01'::date, '2027-12-01'::date, interval '1 month')::date LOOP
    EXECUTE format('CREATE TABLE IF NOT EXISTS dwh.%I PARTITION OF dwh.fact_room_inventory FOR VALUES FROM (%L) TO (%L)',
                   'fact_room_inventory_' || to_char(m, 'YYYYMM'), m, (m + interval '1 month')::date);
  END LOOP;
  CREATE TABLE IF NOT EXISTS dwh.fact_room_inventory_default PARTITION OF dwh.fact_room_inventory DEFAULT;
END $$;

-- Analytic indexes (kept to the minimum: every extra index slows the nightly upsert)
CREATE INDEX IF NOT EXISTS ix_booking_prop_checkin ON dwh.fact_booking (property_sk, check_in_date);
CREATE INDEX IF NOT EXISTS ix_booking_guest        ON dwh.fact_booking (guest_sk);
CREATE INDEX IF NOT EXISTS ix_stay_prop_checkout   ON dwh.fact_guest_stay (property_sk, check_out_date);
CREATE INDEX IF NOT EXISTS ix_stay_booking         ON dwh.fact_guest_stay (booking_id);
CREATE INDEX IF NOT EXISTS ix_review_prop_date     ON dwh.fact_review (property_sk, review_date);
CREATE INDEX IF NOT EXISTS ix_review_booking       ON dwh.fact_review (booking_id);
