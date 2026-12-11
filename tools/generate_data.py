#!/usr/bin/env python3
"""Deterministic synthetic source data for a fictional Guwahati travel agency with 14 properties.

Writes   ref/properties.csv, ref/room_type_map.csv, ref/fx_rates.csv
         <out>/raw/<date>/bookings.csv | room_inventory.csv | guest_stays.csv   (daily files)
         <out>/api/reviews.jsonl                                                (served by tools/mock_api.py)
Built-in problems: INR and USD rates, duplicate guest profiles, room types renamed per property,
late booking amendments, edited reviews, and ~2 % deliberately bad rows (nulls, duplicates, bad refs, bad ranges).
"""
import argparse
import csv
import json
import random
import re
from datetime import date, datetime, timedelta
from itertools import accumulate
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROPS = [  # id, name, city, state, stars, quote currency, booking weight
    ("P01", "Brahmaputra Riverside Hotel", "Guwahati", "Assam", 5, "INR", 14),
    ("P02", "Kamakhya Heritage Inn", "Guwahati", "Assam", 3, "INR", 10),
    ("P03", "Dispur Business Suites", "Guwahati", "Assam", 4, "INR", 9),
    ("P04", "Kaziranga Jungle Lodge", "Kaziranga", "Assam", 4, "USD", 8),
    ("P05", "Shillong Pine Retreat", "Shillong", "Meghalaya", 4, "INR", 8),
    ("P06", "Tezpur Tea Estate Stay", "Tezpur", "Assam", 3, "INR", 5),
    ("P07", "Majuli Island Homestay", "Majuli", "Assam", 2, "INR", 3),
    ("P08", "Tawang Monastery View", "Tawang", "Arunachal Pradesh", 3, "USD", 4),
    ("P09", "Dibrugarh Tea Trail Resort", "Dibrugarh", "Assam", 4, "INR", 6),
    ("P10", "Gangtok Skyline Hotel", "Gangtok", "Sikkim", 4, "INR", 7),
    ("P11", "Cherrapunji Cloud House", "Cherrapunji", "Meghalaya", 3, "INR", 5),
    ("P12", "Jorhat Orchid Hotel", "Jorhat", "Assam", 3, "INR", 4),
    ("P13", "Kohima Hills Lodge", "Kohima", "Nagaland", 3, "INR", 4),
    ("P14", "Aizawl Panorama Inn", "Aizawl", "Mizoram", 3, "INR", 3),
]
TYPES = [("STD", 0.30, 2800), ("DLX", 0.28, 4200), ("SUP", 0.16, 5200), ("FAM", 0.10, 6200), ("EXE", 0.10, 7600), ("STE", 0.06, 11000)]
STAR = {2: 0.7, 3: 0.9, 4: 1.2, 5: 1.8}
ALIAS = {"STD": ["Standard Room", "Std Room", "Classic Room", "Standard Double", "Comfort Room"],
         "DLX": ["Deluxe Room", "DLX", "Deluxe King", "Deluxe Twin", "Premium Room"],
         "SUP": ["Superior Room", "Superior Twin", "SUP Room", "Superior Queen"],
         "FAM": ["Family Room", "Family Quad", "Fam Room", "Family Twin"],
         "EXE": ["Executive Room", "Club Room", "Business Room", "Exec Room"],
         "STE": ["Suite", "Junior Suite", "Executive Suite", "Ste", "Luxury Suite"]}
FIRST = ("Aarav Aditi Ananya Arjun Bhavna Chirag Deepa Dev Divya Farhan Gauri Harsh Isha Jatin Kavya Kunal Lata Manish Meera "
         "Nikhil Nisha Om Pooja Pranav Priya Rahul Riya Rohan Sanjay Sneha Tanvi Uday Varun Vidya Yash Zoya Rituraj Bornali Dhruba").split()
LAST = ("Sharma Patil Deka Borah Gogoi Hazarika Das Kalita Bora Saikia Sarma Choudhury Nath Mehta Iyer Reddy Singh Khan Gupta "
        "Joshi Kulkarni Nair Roy Sen Thakur Bhatt Dutta Phukan Barman Rao").split()
DOMAINS = ["gmail.com", "yahoo.in", "outlook.com", "hotmail.com", "rediffmail.com"]
TEXT = {5: ["Wonderful stay, lovely staff and great views.", "Loved the room and the breakfast, will come back."],
        4: ["Good stay overall, clean room and friendly team.", "Nice location, check-in was quick."],
        3: ["Average stay, room was fine but a bit noisy.", "Okay for the price, nothing special."],
        2: ["Room was not as described and service was slow.", "Disappointing, the bathroom needed repairs."],
        1: ["Very poor experience, would not recommend.", "Dirty room and rude front desk."]}
BOOK_COLS = ["booking_id", "property_id", "room_type_label", "guest_id", "guest_name", "guest_email", "guest_phone", "booking_ts",
             "check_in_date", "check_out_date", "num_guests", "currency", "rate_per_night", "total_amount", "status", "channel", "updated_at"]
INV_COLS = ["property_id", "room_type_label", "inventory_date", "total_rooms", "available_rooms", "base_rate", "currency", "updated_at"]
STAY_COLS = ["stay_id", "booking_id", "property_id", "guest_id", "room_type_label", "room_number", "actual_check_in",
             "actual_check_out", "nights", "currency", "amount_charged", "updated_at"]


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def build_refs(seed):
    rng = random.Random(seed)
    labels, rows = {}, []
    for pid, *_ in PROPS:
        used = set()
        for t, _, _ in TYPES:
            pool = ALIAS[t][:]
            rng.shuffle(pool)
            picks = [a for a in pool if norm(a) not in used][: 2 if rng.random() < 0.3 else 1]   # some have a legacy name
            used.update(norm(a) for a in picks)
            labels[(pid, t)] = picks
            rows += [(pid, a, t) for a in picks]
    sizes = {pid: 40 + 20 * stars + rng.randint(0, 40) for pid, _, _, _, stars, _, _ in PROPS}
    rooms = {(pid, t): max(2, round(sizes[pid] * share)) for pid in sizes for t, share, _ in TYPES}
    fx, v, d = {}, 83.2, date(2026, 1, 1)
    while d <= date(2027, 12, 31):
        v = min(86.0, max(82.0, v + rng.gauss(0, 0.08)))
        fx[d] = round(v, 4)
        d += timedelta(days=1)
    return labels, rows, rooms, fx


def write_csv(path, cols, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: ("" if r.get(c) is None else r[c]) for c in cols})


def generate(out, start, days, bookings_per_day=5200, seed=42, multiplier=1, surge_start=None, surge_end=None,
             write_ref=True, error_rate=0.018):
    out = Path(out)
    labels, map_rows, rooms, fx = build_refs(seed)
    if write_ref:
        (ROOT / "ref").mkdir(exist_ok=True)
        write_csv(ROOT / "ref" / "properties.csv", ["property_id", "name", "city", "state", "star_rating", "quote_currency"],
                  [dict(property_id=p[0], name=p[1], city=p[2], state=p[3], star_rating=p[4], quote_currency=p[5]) for p in PROPS])
        write_csv(ROOT / "ref" / "room_type_map.csv", ["property_id", "source_label", "room_type_code"],
                  [dict(property_id=a, source_label=b, room_type_code=c) for a, b, c in map_rows])
        write_csv(ROOT / "ref" / "fx_rates.csv", ["rate_date", "usd_inr"], [dict(rate_date=k, usd_inr=v) for k, v in fx.items()])

    rng = random.Random(seed * 1000 + int(start.strftime("%Y%m%d")))
    grng = random.Random(seed + 3)                       # guest pool is the same for every run with this seed
    NG = 60000
    guests = []
    for i in range(NG):
        f, l = grng.choice(FIRST), grng.choice(LAST)
        guests.append((f, l, f"{f}.{l}{i}@{grng.choice(DOMAINS)}".lower(), "9" + "".join(grng.choice("0123456789") for _ in range(9)),
                       grng.random() < 0.10))

    def guest_fields(i):
        f, l, email, phone, dupe = guests[i]
        if dupe and rng.random() < 0.35:                 # same person, second profile with messy formatting
            return (f"G{i + 500000:06d}", rng.choice([f"{f.upper()} {l.upper()}", f"{f}  {l}", f"{f[0]}. {l}"]),
                    rng.choice([email.upper(), " " + email, email]),
                    rng.choice([phone, "+91" + phone, f"+91-{phone[:5]}-{phone[5:]}"]))
        return f"G{i:06d}", f"{f} {l}", email, phone

    pid_list = [p[0] for p in PROPS]
    pcum = list(accumulate(p[6] for p in PROPS))
    stars = {p[0]: p[4] for p in PROPS}
    cur = {p[0]: p[5] for p in PROPS}
    tcodes = [t[0] for t in TYPES]
    tcum = list(accumulate(t[1] for t in TYPES))
    base = {t[0]: t[2] for t in TYPES}
    end_date = start + timedelta(days=days - 1)

    def ts(d, lo=0, hi=86399):
        return (datetime(d.year, d.month, d.day) + timedelta(seconds=rng.randint(lo, hi))).strftime("%Y-%m-%d %H:%M:%S")

    def label_for(pid, t, p_primary=0.88):
        lab = labels[(pid, t)]
        return lab[0] if len(lab) == 1 or rng.random() < p_primary else lab[1]

    def season(d):
        return 1.3 if (d.isoweekday() in (5, 6) or (d.month == 12 and d.day >= 20) or (d.month == 1 and d.day <= 5)) else 1.0

    def inject(rows, muts, rate, idkey=None, replace=False):
        for i in rng.sample(range(len(rows)), min(len(rows), max(1, int(len(rows) * rate)))):
            o = rows[i]
            n = dict(o)
            if idkey:
                n[idkey] = o[idkey] + "X"                # a distinct record unless the mutator resets the key
            rng.choice(muts)(n, o)
            if replace:
                rows[i] = n
            else:
                rows.append(n)

    ORPHAN = "BK19990101000001"
    B_MUT = [lambda n, o: n.update(booking_id=""), lambda n, o: n.update(booking_id=o["booking_id"]),
             lambda n, o: n.update(property_id=""), lambda n, o: n.update(property_id="P99"),
             lambda n, o: n.update(room_type_label="Penthouse Z"), lambda n, o: n.update(guest_email="", guest_phone=""),
             lambda n, o: n.update(currency="EUR"), lambda n, o: n.update(total_amount="-1500.00"),
             lambda n, o: n.update(total_amount="99999999.00"), lambda n, o: n.update(check_out_date=n["check_in_date"]),
             lambda n, o: n.update(check_in_date="N/A"), lambda n, o: n.update(num_guests=rng.choice(["0", "42", "2.5"])),
             lambda n, o: n.update(status="UNKNOWN")]
    S_MUT = [lambda n, o: n.update(stay_id=""), lambda n, o: n.update(stay_id=o["stay_id"]),
             lambda n, o: n.update(booking_id=ORPHAN), lambda n, o: n.update(property_id="P99"),
             lambda n, o: n.update(room_type_label="Penthouse Z"), lambda n, o: n.update(currency="EUR"),
             lambda n, o: n.update(amount_charged="0.00"), lambda n, o: n.update(nights=str(int(o["nights"]) + 3)),
             lambda n, o: n.update(actual_check_out=n["actual_check_in"])]
    R_MUT = [lambda n, o: n.update(review_id=None), lambda n, o: n.update(review_id=o["review_id"]),
             lambda n, o: n.update(rating=rng.choice([0, 6, 9, 4.5])), lambda n, o: n.update(booking_id=ORPHAN),
             lambda n, o: n.update(property_id="P99"), lambda n, o: n.update(review_date="2099-01-01")]
    I_MUT = [lambda n, o: n.update(available_rooms=int(n["total_rooms"]) + 5), lambda n, o: n.update(available_rooms=-3),
             lambda n, o: n.update(room_type_label="Penthouse Z"), lambda n, o: n.update(property_id="P99"),
             lambda n, o: n.update(inventory_date=""), lambda n, o: n.update(total_rooms=0),
             lambda n, o: n.update(currency="EUR"), lambda n, o: n.update(base_rate="-100")]

    pending, reviews = {}, []                            # pending[check_out_date] -> bookings that will become stays
    totals = dict(bookings=0, room_inventory=0, guest_stays=0)
    for k in range(days):
        d = start + timedelta(days=k)
        mult = multiplier if (surge_start and surge_start <= d <= surge_end) else 1
        n = max(1, int(rng.gauss(bookings_per_day, bookings_per_day * 0.05) * mult * (1.12 if d.isoweekday() in (5, 6) else 1.0)))
        rows = []
        for i in range(1, n + 1):
            pid = rng.choices(pid_list, cum_weights=pcum)[0]
            t = rng.choices(tcodes, cum_weights=tcum)[0]
            ci = d + timedelta(days=min(int(rng.expovariate(1 / 5)), 21))
            nights = rng.choices([1, 2, 3, 4, 5, 6], weights=[22, 28, 22, 14, 9, 5])[0]
            gid, gname, gemail, gphone = guest_fields(rng.randrange(NG))
            usd = rng.random() < (0.7 if cur[pid] == "USD" else 0.06)
            inr = round(base[t] * STAR[stars[pid]] * season(ci) * rng.uniform(0.9, 1.15), -1)
            rate = round(inr / fx[d], 2) if usd else float(inr)
            r = rng.random()
            status = "CONFIRMED" if r < 0.83 else ("CANCELLED" if r < 0.95 else "NO_SHOW")
            bts = ts(d)
            label = label_for(pid, t)
            row = dict(booking_id=f"BK{d:%Y%m%d}{i:06d}", property_id=pid, room_type_label=label, guest_id=gid, guest_name=gname,
                       guest_email=gemail, guest_phone=gphone, booking_ts=bts, check_in_date=ci.isoformat(),
                       check_out_date=(ci + timedelta(days=nights)).isoformat(), num_guests=rng.choices([1, 2, 3, 4], weights=[25, 50, 15, 10])[0],
                       currency="USD" if usd else "INR", rate_per_night=f"{rate:.2f}", total_amount=f"{round(rate * nights * 1.12, 2):.2f}",
                       status=status, channel=rng.choice(["WEB", "APP", "OTA", "AGENT", "WALKIN"]), updated_at=bts)
            rows.append(row)
            if status == "CONFIRMED":
                pending.setdefault(ci + timedelta(days=nights), []).append(
                    dict(row=row, check_in=ci, nights=nights, label=label, booked=d))
        for _ in range(int(n * 0.02)):                   # late amendments: a future booking gets cancelled
            lst = pending.get(d + timedelta(days=rng.randint(2, 15)))
            if lst:
                j = rng.randrange(len(lst))
                if lst[j]["check_in"] > d and lst[j]["booked"] < d:
                    b = lst.pop(j)
                    rows.append(dict(b["row"], status="CANCELLED", updated_at=ts(d)))
        inject(rows, B_MUT, error_rate, "booking_id")
        rng.shuffle(rows)
        write_csv(out / "raw" / d.isoformat() / "bookings.csv", BOOK_COLS, rows)
        totals["bookings"] += len(rows)

        inv = []
        for pid in pid_list:
            for t in tcodes:
                tot = rooms[(pid, t)]
                occ = min(0.97, max(0.2, 0.55 + (0.15 if d.isoweekday() in (5, 6) else 0) + (0.2 if season(d) > 1.2 else 0) + rng.gauss(0, 0.07)))
                inr = round(base[t] * STAR[stars[pid]] * season(d) * rng.uniform(0.95, 1.1), -1)
                inv.append(dict(property_id=pid, room_type_label=label_for(pid, t, 0.9), inventory_date=d.isoformat(), total_rooms=tot,
                                available_rooms=max(0, min(tot, tot - round(tot * occ))),
                                base_rate=f"{round(inr / fx[d], 2):.2f}" if cur[pid] == "USD" else f"{inr:.2f}",
                                currency=cur[pid], updated_at=f"{d} 23:30:00"))
        inject(inv, I_MUT, 0.03, replace=True)
        inv.append(dict(rng.choice(inv)))               # one exact duplicate row per day
        write_csv(out / "raw" / d.isoformat() / "room_inventory.csv", INV_COLS, inv)
        totals["room_inventory"] += len(inv)

        stays = []
        for b in pending.pop(d, []):
            r0 = b["row"]
            amt = round(float(r0["total_amount"]) * (1 + rng.choice([0] * 8 + [0.03, 0.08])), 2)
            st = dict(stay_id=f"ST{d:%Y%m%d}{len(stays) + 1:06d}", booking_id=r0["booking_id"], property_id=r0["property_id"],
                      guest_id=r0["guest_id"], room_type_label=b["label"], room_number=str(rng.randint(101, 620)),
                      actual_check_in=b["check_in"].isoformat(), actual_check_out=d.isoformat(), nights=b["nights"],
                      currency=r0["currency"], amount_charged=f"{amt:.2f}", updated_at=ts(d, 36000, 46000))
            stays.append(st)
            if rng.random() < 0.18:                      # review, created 0-3 days after check-out, sometimes edited later
                lag = rng.choice([0, 0, 1, 1, 2, 3])
                rating = rng.choices([1, 2, 3, 4, 5], weights=[4, 6, 14, 34, 42])[0]
                rv = dict(review_id=f"RV{d:%Y%m%d}{len(stays):06d}", booking_id=st["booking_id"], property_id=st["property_id"],
                          guest_id=st["guest_id"], rating=rating, review_text=rng.choice(TEXT[rating]),
                          review_date=(d + timedelta(days=lag)).isoformat(), updated_at=ts(d + timedelta(days=lag), 40000, 86000))
                reviews.append(rv)
                if rng.random() < 0.04:
                    reviews.append(dict(rv, rating=max(1, min(5, rating + rng.choice([-1, 1]))), review_text=rv["review_text"] + " Edited.",
                                        updated_at=ts(d + timedelta(days=lag + rng.randint(3, 15)))))
        inject(stays, S_MUT, error_rate, "stay_id")
        rng.shuffle(stays)
        write_csv(out / "raw" / d.isoformat() / "guest_stays.csv", STAY_COLS, stays)
        totals["guest_stays"] += len(stays)

    reviews = [r for r in reviews if r["updated_at"][:10] <= end_date.isoformat()]
    inject(reviews, R_MUT, error_rate, "review_id")
    reviews.sort(key=lambda r: r["updated_at"])
    (out / "api").mkdir(parents=True, exist_ok=True)
    with open(out / "api" / "reviews.jsonl", "w", encoding="utf-8") as f:
        for r in reviews:
            f.write(json.dumps(r) + "\n")
    totals["reviews"] = len(reviews)
    totals["total"] = sum(totals.values())
    return totals


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data"))
    ap.add_argument("--start", default="2026-10-01")
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--bookings-per-day", type=int, default=5200)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--multiplier", type=int, default=1)
    ap.add_argument("--surge-start")
    ap.add_argument("--surge-end")
    ap.add_argument("--no-ref", action="store_true", help="do not rewrite ref/*.csv")
    a = ap.parse_args()
    ss = date.fromisoformat(a.surge_start) if a.surge_start else None
    se = date.fromisoformat(a.surge_end) if a.surge_end else None
    print(json.dumps(generate(a.out, date.fromisoformat(a.start), a.days, a.bookings_per_day, a.seed, a.multiplier, ss, se, write_ref=not a.no_ref)))
