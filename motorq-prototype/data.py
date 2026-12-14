"""Synthetic data generator. All figures are SYNTHETIC and illustrative.

Swap this module out once the real assignment defines its data.
Seeded so every run is reproducible.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BRANCHES = [
    # id, name, region, x_km, y_km (for distance-based transfer cost)
    ("JFK", "JFK Airport", "NY Metro", 22, -8),
    ("LGA", "LaGuardia", "NY Metro", 12, 4),
    ("MID", "Midtown", "NY Metro", 0, 0),
    ("EWR", "Newark Airport", "NJ", -18, -12),
    ("STM", "Stamford", "CT", 45, 35),
    ("WPL", "White Plains", "NY North", 25, 40),
]


def make_branches(seed: int = 7, scenario: str = "imbalanced") -> pd.DataFrame:
    """Return one row per branch.

    scenario:
      "imbalanced"  airports short, suburbs long (moves should pay off)
      "balanced"    supply close to demand everywhere (doing nothing should win)
      "noisy"       imbalanced but forecasts are unreliable and one branch has missing data
    """
    rng = np.random.default_rng(seed)
    rows = []
    for bid, name, region, x, y in BRANCHES:
        fleet = int(rng.integers(40, 90))
        if scenario == "balanced":
            demand = fleet * rng.uniform(0.92, 1.02)
        elif bid in ("JFK", "LGA", "EWR"):
            demand = fleet * rng.uniform(1.15, 1.35)   # airports run short
        else:
            demand = fleet * rng.uniform(0.60, 0.80)   # suburbs sit idle
        error_pct = 0.10 if scenario != "noisy" else 0.30
        rows.append(
            dict(
                branch_id=bid,
                name=name,
                region=region,
                x_km=x,
                y_km=y,
                fleet=fleet,
                forecast_daily_demand=round(float(demand), 1),
                forecast_error_pct=error_pct,
                rate_per_day=round(float(rng.uniform(55, 95)), 2),
            )
        )
    df = pd.DataFrame(rows)
    if scenario == "noisy":
        df.loc[df.branch_id == "STM", "forecast_daily_demand"] = np.nan  # missing feed
    return df


def transfer_cost(a: pd.Series, b: pd.Series, per_km: float = 1.6, fixed: float = 45.0) -> float:
    """Cost to move one vehicle from branch a to branch b (driver time + fuel), synthetic."""
    km = float(np.hypot(a.x_km - b.x_km, a.y_km - b.y_km))
    return round(fixed + per_km * km, 2)
