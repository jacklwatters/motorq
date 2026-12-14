"""Synthetic data for a truck rental network. All figures are SYNTHETIC and illustrative.

One row per branch x truck class. Units: trucks, rentals/day, USD, miles.
Seeded so every run is reproducible.

Columns
  on_hand              trucks on the lot today (day 0)
  daily_demand         trucks needed on the lot per day (rentals/day, mean)
  net_one_way_flow     trucks/day: one-way returns in minus one-way departures out
                       (+ piles up, - drains). Sums to ~0 per class: trucks are conserved.
  one_way_volume_out   trucks/day leaving this branch on one-way rentals (gross)
  spike_extra          extra trucks/day needed during a demand spike (0 if none)
  spike_start          first day of the spike (day index, 0 = today)
  spike_days           length of the spike in days
Gross one-way returns INTO a branch = one_way_volume_out + net_one_way_flow.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

SCENARIOS = ["chronic_drain", "acute_spike", "balanced", "missing_data"]
# Scenarios with a broken feed -> the same network with complete data (for "cost of the missing feed")
COMPLETE_DATA_VERSION = {"missing_data": "chronic_drain"}
CLASSES = ["pickup", "box", "moving"]

# Value of one rental day by class (USD)
RENTAL_DAY_VALUE = {"pickup": 70.0, "box": 110.0, "moving": 130.0}

BRANCHES = [
    # id, name, x_miles, y_miles
    ("DTN", "Downtown", 0, 0),
    ("UNI", "University District", 4, 6),
    ("IND", "Airport Industrial", -10, -6),
    ("NOR", "North Suburbs", 6, 22),
    ("LAK", "Lakeside", -14, 12),
    ("EXR", "Exurb Retail Park", 28, 30),
]

# Typical daily demand per class at a mid-size branch (rentals/day)
BASE_DEMAND = {"pickup": 6.0, "box": 8.0, "moving": 5.0}

# chronic_drain: city branches lose trucks every day to one-way moves out to the suburbs.
DRAIN = {  # branch -> class -> trucks/day lost (net)
    "DTN": {"pickup": 0.5, "box": 1.5, "moving": 1.0},
    "UNI": {"pickup": 0.0, "box": 1.0, "moving": 0.5},
}
# Where the drained trucks pile up (share of the total drain)
SINKS = {"NOR": 0.6, "EXR": 0.4}

# Haul parameters (SYNTHETIC). Box/moving are driven one at a time by staff;
# pickups go on a car-hauler, up to 5 per load.
HAUL = {
    "driven": {"fixed": 75.0, "per_mile": 1.20, "capacity": 1, "lead_days": 1},
    "hauler": {"fixed": 400.0, "per_mile": 3.00, "capacity": 5, "lead_days": 2},
}
HAUL_MODE = {"pickup": "hauler", "box": "driven", "moving": "driven"}


def make_fleet(scenario: str = "chronic_drain", seed: int = 7) -> pd.DataFrame:
    """Return one row per branch x class for the given scenario."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; use one of {SCENARIOS}")
    rng = np.random.default_rng(seed)
    drains = DRAIN if scenario in ("chronic_drain", "missing_data") else {}

    rows = []
    for bid, name, x, y in BRANCHES:
        for cls in CLASSES:
            demand = round(BASE_DEMAND[cls] * rng.uniform(0.85, 1.15), 1)
            drain = drains.get(bid, {}).get(cls, 0.0)
            total_drain = sum(d.get(cls, 0.0) for d in drains.values())
            net = -drain + SINKS.get(bid, 0.0) * total_drain
            base_out = round(rng.uniform(0.5, 1.0), 1)   # one-way trips any branch sends out
            out = base_out + max(0.0, -net)              # drained branches send more out
            if drain > 0:
                on_hand = math.ceil(demand) + 2          # fine today, short within days
            elif net > 0:
                on_hand = math.ceil(demand) + 3          # already a little long, getting longer
            else:
                on_hand = math.ceil(demand) + 1
            rows.append(dict(
                branch_id=bid, name=name, x_miles=x, y_miles=y, truck_class=cls,
                on_hand=int(on_hand), daily_demand=float(demand),
                net_one_way_flow=round(float(net), 2), one_way_volume_out=round(float(out), 2),
                spike_extra=0.0, spike_start=0, spike_days=0,
                rental_day_value=RENTAL_DAY_VALUE[cls],
            ))
    df = pd.DataFrame(rows)

    if scenario == "acute_spike":
        # End-of-semester move-out: University District needs 5 extra box and moving trucks/day
        # for 5 days starting day 2. No structural drain anywhere.
        m = (df.branch_id == "UNI") & df.truck_class.isin(["box", "moving"])
        df.loc[m, ["spike_extra", "spike_start", "spike_days"]] = [5.0, 2, 5]
    if scenario == "missing_data":
        # Lakeside's one-way feed is down: flow unknown, must not be guessed.
        df.loc[df.branch_id == "LAK", "net_one_way_flow"] = np.nan
    return df


def daily_demand_series(row: pd.Series, horizon: int) -> np.ndarray:
    """Trucks needed per day for days 0..horizon-1, including any spike."""
    d = np.full(horizon, float(row.daily_demand))
    s, n = int(row.spike_start), int(row.spike_days)
    d[s:s + n] += float(row.spike_extra)
    return d


def miles(a: pd.Series, b: pd.Series) -> float:
    return float(math.hypot(a.x_miles - b.x_miles, a.y_miles - b.y_miles))


def haul_cost(truck_class: str, distance_miles: float, k: int, haul: dict | None = None) -> tuple[float, int]:
    """Cost (USD) and lead time (days) to move k trucks of a class over a distance."""
    haul = haul or HAUL
    if k <= 0:
        return 0.0, 0
    p = haul[HAUL_MODE[truck_class]]
    trips = math.ceil(k / p["capacity"])
    return round(trips * (p["fixed"] + p["per_mile"] * distance_miles), 2), int(p["lead_days"])


if __name__ == "__main__":
    pd.set_option("display.width", 160)
    for sc in SCENARIOS:
        df = make_fleet(sc)
        print(f"\n=== {sc}")
        print(df[["branch_id", "truck_class", "on_hand", "daily_demand", "net_one_way_flow",
                  "one_way_volume_out", "spike_extra", "spike_start", "spike_days"]].to_string(index=False))
        print("net flow sum by class (should be ~0):",
              df.groupby("truck_class").net_one_way_flow.sum().round(3).to_dict())
    print("\nhaul examples, NOR->DTN ~22.8 mi:",
          "box x3", haul_cost("box", 22.8, 3), "| pickup x3", haul_cost("pickup", 22.8, 3),
          "| pickup x6", haul_cost("pickup", 22.8, 6))
