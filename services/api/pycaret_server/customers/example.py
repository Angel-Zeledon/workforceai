"""A deterministic example orders table (a small online shop) to try the customer pack."""

from __future__ import annotations

import numpy as np
import pandas as pd

PRODUCTS = ("Camiseta", "Sudadera", "Gorra", "Mochila", "Botella", "Zapatillas", "Calcetines", "Cinturon")
PRICES = (19.9, 44.9, 14.9, 39.9, 12.5, 79.0, 8.9, 24.5)
CHANNELS = ("organic", "email", "ads", "social")


def example_orders(customers: int = 1500, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2024-12-01")
    horizon = 730
    rows: list[tuple[str, str, str, float, str, str]] = []
    order_no = 10000
    for c in range(customers):
        join = int(rng.integers(0, horizon - 20))
        channel = str(rng.choice(CHANNELS, p=[0.4, 0.25, 0.25, 0.1]))
        loyal = rng.random() < 0.25
        rate = rng.gamma(2.0, 1 / 70) if loyal else rng.gamma(1.2, 1 / 200)
        lifetime = rng.exponential(420 if loyal else 120)
        favourite = int(rng.integers(0, len(PRODUCTS)))
        day = float(join)
        first = True
        while day < min(horizon, join + lifetime) or first:
            first = False
            order_no += 1
            n_items = 1 + int(rng.random() < 0.3) + int(rng.random() < 0.1)
            for _ in range(n_items):
                p = favourite if rng.random() < 0.5 else int(rng.integers(0, len(PRODUCTS)))
                qty = 1 + int(rng.random() < 0.2)
                price = PRICES[p] * float(rng.uniform(0.9, 1.0))
                rows.append(
                    (
                        f"C{c + 1:05d}",
                        f"P{order_no}",
                        (start + pd.Timedelta(days=int(day))).strftime("%Y-%m-%d"),
                        round(price * qty, 2),
                        PRODUCTS[p],
                        channel,
                    )
                )
            day += max(1.0, float(rng.exponential(1 / max(rate, 1e-3))))
    df = pd.DataFrame(
        rows, columns=["customer_id", "order_id", "order_date", "amount", "product", "channel"]
    )
    return df.sort_values(["order_date", "order_id"], kind="stable").reset_index(drop=True)
