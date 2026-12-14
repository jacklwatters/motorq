"""Decision engine: deterministic, testable, no UI and no LLM in here.

Question it answers: which vehicle moves between branches pay for themselves,
and is doing nothing the better choice?

Method (greedy marginal value, explainable line by line):
  For a move of one vehicle from branch A to branch B over the horizon:
    gain  = P(B's demand exceeds its current fleet)     x B's daily rate x horizon days
    loss  = P(A's demand exceeds its fleet minus one)   x A's daily rate x horizon days
    net   = gain - loss - transfer cost
  Demand is treated as normal around the forecast, with its stated error.
  Repeatedly take the best move with net above the minimum, update fleets, stop
  when nothing clears the bar. If nothing clears it, the answer is "do nothing".
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import pandas as pd

from data import transfer_cost


@dataclass
class Assumptions:
    horizon_days: int = 7
    min_net_per_move: float = 50.0      # don't bother below this ($)
    max_moves: int = 40                 # operational capacity for transfers
    forecast_trust: float = 1.0         # >1 widens uncertainty (less trust in forecasts)
    per_km_cost: float = 1.6
    fixed_move_cost: float = 45.0


@dataclass
class Move:
    from_id: str
    to_id: str
    gain: float
    loss: float
    cost: float

    @property
    def net(self) -> float:
        return self.gain - self.loss - self.cost

    def reason(self) -> str:
        return (
            f"Expected ${self.gain:,.0f} more revenue at {self.to_id}, "
            f"${self.loss:,.0f} given up at {self.from_id}, "
            f"${self.cost:,.0f} to move: net ${self.net:,.0f}"
        )


@dataclass
class Plan:
    moves: list[Move] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)   # branches skipped and why

    @property
    def total_net(self) -> float:
        return sum(m.net for m in self.moves)


def _p_demand_exceeds(fleet: float, mean: float, sd: float) -> float:
    """P(demand > fleet) for demand ~ Normal(mean, sd)."""
    if sd <= 0:
        return 1.0 if mean > fleet else 0.0
    z = (fleet - mean) / sd
    return 0.5 * math.erfc(z / math.sqrt(2))


def plan_moves(branches: pd.DataFrame, a: Assumptions | None = None) -> Plan:
    a = a or Assumptions()
    plan = Plan()

    usable = branches.copy()
    bad = usable["forecast_daily_demand"].isna() | (usable["fleet"] <= 0)
    for _, r in usable[bad].iterrows():
        plan.excluded.append(f"{r.branch_id}: missing or invalid forecast, held as-is for human review")
    usable = usable[~bad].reset_index(drop=True)

    fleet = dict(zip(usable.branch_id, usable.fleet.astype(int)))
    rows = {r.branch_id: r for _, r in usable.iterrows()}

    def sd(r) -> float:
        return r.forecast_daily_demand * r.forecast_error_pct * a.forecast_trust

    for _ in range(a.max_moves):
        best: Move | None = None
        for src, rs in rows.items():
            if fleet[src] <= 1:
                continue
            loss = _p_demand_exceeds(fleet[src] - 1, rs.forecast_daily_demand, sd(rs)) \
                * rs.rate_per_day * a.horizon_days
            for dst, rd in rows.items():
                if dst == src:
                    continue
                gain = _p_demand_exceeds(fleet[dst], rd.forecast_daily_demand, sd(rd)) \
                    * rd.rate_per_day * a.horizon_days
                cost = transfer_cost(rs, rd, a.per_km_cost, a.fixed_move_cost)
                m = Move(src, dst, round(gain, 2), round(loss, 2), cost)
                if best is None or m.net > best.net:
                    best = m
        if best is None or best.net < a.min_net_per_move:
            break
        plan.moves.append(best)
        fleet[best.from_id] -= 1
        fleet[best.to_id] += 1
    return plan


def summarize(plan: Plan) -> pd.DataFrame:
    """Group single-vehicle moves into lanes (A -> B: n vehicles)."""
    if not plan.moves:
        return pd.DataFrame(columns=["from", "to", "vehicles", "gain", "loss", "cost", "net"])
    df = pd.DataFrame(
        [dict(**{"from": m.from_id, "to": m.to_id}, gain=m.gain, loss=m.loss, cost=m.cost, net=m.net)
         for m in plan.moves]
    )
    out = df.groupby(["from", "to"], as_index=False).agg(
        vehicles=("net", "size"), gain=("gain", "sum"), loss=("loss", "sum"),
        cost=("cost", "sum"), net=("net", "sum"))
    return out.sort_values("net", ascending=False).reset_index(drop=True)


def branch_impact(branches: pd.DataFrame, plan: Plan) -> pd.DataFrame:
    """Per-branch view, so each branch manager sees what the plan does to them."""
    imp = branches[["branch_id", "name", "fleet"]].copy()
    imp["vehicles_in"] = imp.branch_id.map(lambda b: sum(m.to_id == b for m in plan.moves))
    imp["vehicles_out"] = imp.branch_id.map(lambda b: sum(m.from_id == b for m in plan.moves))
    imp["revenue_change"] = imp.branch_id.map(
        lambda b: sum(m.gain for m in plan.moves if m.to_id == b)
        - sum(m.loss for m in plan.moves if m.from_id == b))
    imp["fleet_after"] = imp.fleet + imp.vehicles_in - imp.vehicles_out
    return imp
