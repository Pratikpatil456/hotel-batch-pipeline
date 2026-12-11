#!/usr/bin/env python3
"""Builds docs/data_model.png (+ .dot, .mmd) and docs/pipeline_flow.png from the table definitions below."""
import subprocess
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
FACT, DIM, REF = "#fde68a", "#bfdbfe", "#e5e7eb"
T = {  # name: (colour, [columns])
    "fact_booking": (FACT, ["booking_id PK", "property_sk FK", "room_type_sk FK", "guest_sk FK", "booking_date FK", "check_in_date FK",
                            "check_out_date FK", "nights, num_guests, status, channel", "currency, rate_per_night, total_amount",
                            "fx_rate, total_amount_inr", "updated_at, batch_date, last_batch_date"]),
    "fact_guest_stay": (FACT, ["stay_id PK", "booking_id (checked vs fact_booking)", "property_sk FK", "room_type_sk FK", "guest_sk FK",
                               "check_in_date FK", "check_out_date FK", "nights, room_number", "currency, amount_charged",
                               "fx_rate, amount_charged_inr", "updated_at, batch_date, last_batch_date"]),
    "fact_review": (FACT, ["review_id PK", "booking_id (checked vs fact_booking)", "property_sk FK", "guest_sk FK", "review_date FK",
                           "rating (1-5), review_text", "updated_at, batch_date, last_batch_date"]),
    "fact_room_inventory": (FACT, ["property_sk PK,FK", "room_type_sk PK,FK", "inventory_date PK,FK", "total_rooms, available_rooms",
                                   "base_rate, currency, fx_rate, base_rate_inr", "updated_at, batch_date, last_batch_date"]),
    "dim_property": (DIM, ["property_sk PK", "property_id (natural key)", "name, city, state", "star_rating, quote_currency"]),
    "dim_room_type": (DIM, ["room_type_sk PK", "room_type_code (STD DLX SUP FAM EXE STE)", "room_type_name, max_occupancy"]),
    "dim_guest": (DIM, ["guest_sk PK", "guest_key (hash of e-mail / phone)", "full_name, email, phone", "first_seen_date, last_seen_date"]),
    "dim_date": (DIM, ["date_id PK", "year, quarter, month, day, iso_dow", "is_weekend, is_holiday, holiday_name",
                       "is_long_weekend, is_winter_season"]),
    "guest_xref": (REF, ["source_guest_id PK", "guest_sk FK  (duplicate profiles map to one guest)"]),
    "ref_room_type_map": (REF, ["property_id + label_norm PK", "source_label", "room_type_code FK  (renamed room types)"]),
    "ref_fx_rate": (REF, ["rate_date PK", "usd_inr"]),
}
EDGES = [("fact_booking", "dim_property"), ("fact_booking", "dim_room_type"), ("fact_booking", "dim_guest"), ("fact_booking", "dim_date"),
         ("fact_guest_stay", "dim_property"), ("fact_guest_stay", "dim_room_type"), ("fact_guest_stay", "dim_guest"), ("fact_guest_stay", "dim_date"),
         ("fact_review", "dim_property"), ("fact_review", "dim_guest"), ("fact_review", "dim_date"),
         ("fact_room_inventory", "dim_property"), ("fact_room_inventory", "dim_room_type"), ("fact_room_inventory", "dim_date"),
         ("guest_xref", "dim_guest"), ("ref_room_type_map", "dim_property"), ("ref_room_type_map", "dim_room_type"),
         ("fact_guest_stay", "fact_booking"), ("fact_review", "fact_booking")]


def table_html(name, colour, cols):
    rows = "".join(f'<TR><TD ALIGN="LEFT">{c}</TD></TR>' for c in cols)
    return (f'<<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="4"><TR><TD BGCOLOR="{colour}"><B>{name}</B></TD></TR>{rows}</TABLE>>')


def build_model():
    dot = ['digraph model {', 'rankdir=LR; nodesep=0.35; ranksep=1.3; splines=true; bgcolor="white";',
           'node [shape=plain fontname="Helvetica" fontsize=10]; edge [color="#6b7280" arrowsize=0.6];']
    dot += [f'{n} [label={table_html(n, c, cols)}];' for n, (c, cols) in T.items()]
    dot += [f'{a} -> {b}' + (' [style=dashed]' if a.startswith("fact_") and b == "fact_booking" else "") + ";" for a, b in EDGES]
    dot.append("}")
    (DOCS / "data_model.dot").write_text("\n".join(dot))
    subprocess.run(["dot", "-Tpng", "-Gdpi=130", str(DOCS / "data_model.dot"), "-o", str(DOCS / "data_model.png")], check=True)
    mm = ["erDiagram"] + [f"  {b.upper()} ||--o{{ {a.upper()} : \"{b}\"" for a, b in EDGES if b != "fact_booking"]
    (DOCS / "data_model.mmd").write_text("\n".join(mm) + "\n")


def build_flow():
    steps = [("Sources", "#fef3c7", ["3 daily CSV files", "+ reviews API"]),
             ("1 Extract", "#dbeafe", ["read raw strings,", "dates after watermark"]),
             ("2 Parse and clean", "#dbeafe", ["types, USD to INR,", "room types, guest key"]),
             ("3 Quality checks", "#fecaca", ["null, duplicate, ref,", "range. Bad rows go to", "quarantine + alert"]),
             ("4 Stage", "#dbeafe", ["COPY into unlogged", "staging tables"]),
             ("5 Upsert", "#bbf7d0", ["ON CONFLICT DO UPDATE", "into the star schema"]),
             ("6 Reconcile", "#bbf7d0", ["source vs warehouse,", "then move watermark", "mismatch = alert"])]
    dot = ['digraph flow {', 'rankdir=TB; nodesep=0.3; ranksep=0.6; bgcolor="white";',
           'node [shape=box style="rounded,filled" fontname="Helvetica" fontsize=14 width=2.5 height=1.2]; edge [color="#374151"];']
    for i, (t, c, lines) in enumerate(steps):
        label = "\\n".join([t] + lines)
        dot.append(f'n{i} [label="{label}" fillcolor="{c}"];')
    dot += ['{rank=same; n0; n1; n2; n3}', '{rank=same; n6; n5; n4}', 'n6 -> n5 [style=invis]; n5 -> n4 [style=invis];']
    dot += [f"n{i} -> n{i + 1}" + (" [constraint=false]" if i >= 4 else "") + ";" for i in range(len(steps) - 1)]   # second row runs right to left
    dot.append("}")
    (DOCS / "pipeline_flow.dot").write_text("\n".join(dot))
    subprocess.run(["dot", "-Tpng", "-Gdpi=130", str(DOCS / "pipeline_flow.dot"), "-o", str(DOCS / "pipeline_flow.png")], check=True)


if __name__ == "__main__":
    build_model()
    build_flow()
