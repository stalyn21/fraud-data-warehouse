"""Synthetic data with the same columns as the Kaggle dataset."""

import csv
import random
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

COLUMNS = [
    "trans_date_trans_time",
    "cc_num",
    "merchant",
    "category",
    "amt",
    "first",
    "last",
    "gender",
    "street",
    "city",
    "state",
    "zip",
    "lat",
    "long",
    "city_pop",
    "job",
    "dob",
    "trans_num",
    "unix_time",
    "merch_lat",
    "merch_long",
    "is_fraud",
]
CITIES = (
    ("Houston", "TX", "77001", 29.7604, -95.3698, 2304580),
    ("Denver", "CO", "80201", 39.7392, -104.9903, 715522),
    ("Orlando", "FL", "32801", 28.5383, -81.3792, 307573),
    ("Boise", "ID", "83701", 43.6150, -116.2023, 235684),
    ("Albany", "NY", "12201", 42.6526, -73.7562, 99224),
)
CATEGORIES = ("grocery_pos", "gas_transport", "shopping_net", "misc_net", "food_dining", "travel")
JOBS = ("Engineer, civil", "Nurse", "Teacher", "Accountant", "Chef", "Surveyor, minerals")
RISKY = ("shopping_net", "misc_net")


def generate(path: Path, rows: int, seed: int, start: date, days: int) -> None:
    # Reproducible sample data, not security-sensitive.
    rng = random.Random(seed)  # noqa: S311
    # Customers do not depend on the seed, so different files share them.
    people = random.Random(0)  # noqa: S311
    customers: list[dict[str, Any]] = [
        {
            "cc_num": f"4{people.randrange(10**15):015d}",
            "gender": people.choice("FM"),
            "place": people.choice(CITIES),
            "job": people.choice(JOBS),
            "dob": date(1940, 1, 1) + timedelta(days=people.randrange(22_000)),
        }
        for _ in range(200)
    ]
    merchants = [(f"fraud_Merchant {i:03d}", CATEGORIES[i % len(CATEGORIES)]) for i in range(120)]
    first_second = datetime(start.year, start.month, start.day)
    offsets = sorted(rng.randrange(days * 86_400) for _ in range(rows))

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, COLUMNS)
        writer.writeheader()
        for offset in offsets:
            occurred_at = first_second + timedelta(seconds=offset)
            customer = rng.choice(customers)
            merchant, category = rng.choice(merchants)
            city, state, zip_code, lat, long, population = customer["place"]
            risk = 0.003
            if occurred_at.hour >= 22 or occurred_at.hour <= 3:
                risk *= 4
            if category in RISKY:
                risk *= 2
            is_fraud = rng.random() < risk
            amount = rng.lognormvariate(6, 0.5) if is_fraud else rng.lognormvariate(3.5, 1)
            writer.writerow(
                {
                    "trans_date_trans_time": occurred_at.isoformat(sep=" "),
                    "cc_num": customer["cc_num"],
                    "merchant": merchant,
                    "category": category,
                    "amt": f"{max(amount, 1):.2f}",
                    "first": "Sample",
                    "last": "Customer",
                    "gender": customer["gender"],
                    "street": "1 Example Street",
                    "city": city,
                    "state": state,
                    "zip": zip_code,
                    "lat": lat,
                    "long": long,
                    "city_pop": population,
                    "job": customer["job"],
                    "dob": customer["dob"],
                    "trans_num": f"{rng.getrandbits(128):032x}",
                    "unix_time": 0,
                    "merch_lat": f"{lat + rng.uniform(-1, 1):.6f}",
                    "merch_long": f"{long + rng.uniform(-1, 1):.6f}",
                    "is_fraud": int(is_fraud),
                }
            )
