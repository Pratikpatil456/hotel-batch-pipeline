-- Staging: UNLOGGED (no WAL = fast, and safe because any day can be rebuilt from source).
-- Each table holds typed, validated rows for a batch_date; a re-run deletes that day first.
CREATE UNLOGGED TABLE IF NOT EXISTS stg.bookings (
    batch_date date NOT NULL, booking_id text NOT NULL, property_id text, room_type_code text,
    guest_id text, guest_name text, guest_email text, guest_phone text, guest_key text,
    booking_ts timestamp, booking_date date, check_in_date date, check_out_date date,
    nights int, num_guests int, currency text, rate_per_night numeric, total_amount numeric,
    fx_rate numeric, amount_inr numeric, rate_inr numeric, channel text, status text, updated_at timestamp,
    PRIMARY KEY (batch_date, booking_id));

CREATE UNLOGGED TABLE IF NOT EXISTS stg.room_inventory (
    batch_date date NOT NULL, property_id text NOT NULL, room_type_code text NOT NULL, inventory_date date NOT NULL,
    total_rooms int, available_rooms int, base_rate numeric, currency text, fx_rate numeric, base_rate_inr numeric,
    updated_at timestamp,
    PRIMARY KEY (batch_date, property_id, room_type_code, inventory_date));

CREATE UNLOGGED TABLE IF NOT EXISTS stg.guest_stays (
    batch_date date NOT NULL, stay_id text NOT NULL, booking_id text, property_id text, room_type_code text,
    room_number text, check_in_date date, check_out_date date, nights int, currency text,
    amount_charged numeric, fx_rate numeric, amount_inr numeric, updated_at timestamp,
    PRIMARY KEY (batch_date, stay_id));

CREATE UNLOGGED TABLE IF NOT EXISTS stg.reviews (
    batch_date date NOT NULL, review_id text NOT NULL, booking_id text, property_id text,
    rating int, review_text text, review_date date, updated_at timestamp,
    PRIMARY KEY (batch_date, review_id));
