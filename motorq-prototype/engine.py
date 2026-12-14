"""Decision engine: deterministic, testable, no UI and no LLM in here.

Question it answers: for each branch x truck class heading for a shortage, which of
  do nothing | haul | pricing | haul + pricing
recovers the most rental-day value net of every cost, and what does each cost per
recovered rental day?

Model (mean-based, explainable line by line):
  stock[0] = on_hand (+ any trucks arriving or leaving today)
  stock[t] = max(0, stock[t-1] + net_one_way_flow + arrivals/departures on day t)
  lost rental days = sum over days of max(0, demand - stock)
  idle truck days  = sum over days of max(0, stock - demand)

  Haul k trucks: taken today from the nearest donors that stay above demand on every day
    of the horizon (so a donor is never made short); they arrive after the class lead time.
  Pricing at incentive $i per one-way return to the short branch:
    redirect_rate = min(max_redirect, elasticity * i)
    redirected trucks/day = redirect_rate * one-way returns landing at SURPLUS branches
    (same class) within max_redirect_miles of the short branch; effect starts on pricing_start_day.
    incentive cost = i * redirected/day * active days
                   + leakage: i * returns that would have come here anyway * active days
  net = recovered days * rental-day value - haul cost - incentive cost
        - value of any rental days lost at donor or surplus branches
  "Do nothing" is the net 0 baseline; an option must beat it by min_net_value.

Imbalances compete for the same donor trucks and redirect pool: they are decided in order
of value at risk, and each decision is applied before the next one is evaluated.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from data import HAUL, daily_demand_series, haul_cost

DO_NOTHING, HAUL_ONLY, PRICING, HYBRID = "do nothing", "haul", "pricing", "haul + pricing"
OPTION_NAMES = [DO_NOTHING, HAUL_ONLY, PRICING, HYBRID]
REQUIRED = ["on_hand", "daily_demand", "net_one_way_flow", "one_way_volume_out", "rental_day_value"]


@dataclass
class Assumptions:
    horizon_days: int = 14
    elasticity_per_dollar: float = 0.01   # share of one-way renters redirected per $ of incentive
    max_redirect_rate: float = 0.40       # cap: most renters go where they need to go
    incentive_levels: tuple = (0, 10, 20, 30, 40)
    max_incentive: float = 40.0
    pricing_start_day: int = 2            # time to publish the price and for renters to react
    max_redirect_miles: float = 15.0      # renters only detour to a branch this close to where they were going
    min_net_value: float = 0.0            # an option must beat doing nothing by at least this
    rental_day_value: dict | None = None  # override per class, e.g. {"box": 120}
    haul: dict | None = None              # override data.HAUL
    credit_share: float = 0.5             # share of recovered value credited to source branches


@dataclass
class Option:
    name: str
    truck_class: str
    target: str
    value_per_day: float
    haul_from: list = field(default_factory=list)     # [(branch, trucks, miles, cost)]
    lead_days: int = 0
    incentive: float = 0.0
    redirect_rate: float = 0.0
    redirected_from: dict = field(default_factory=dict)  # branch -> trucks/day
    recovered_days: float = 0.0
    haul_cost: float = 0.0
    redirect_paid: float = 0.0
    leakage: float = 0.0
    side_effect_days: float = 0.0
    _delta: object = field(default=None, repr=False)   # target's per-day changes, for _apply
    _side: dict = field(default_factory=dict, repr=False)  # donor/surplus branch changes

    @property
    def trucks_hauled(self) -> int:
        return sum(k for _, k, _, _ in self.haul_from)

    @property
    def redirected_per_day(self) -> float:
        return sum(self.redirected_from.values())

    @property
    def incentive_cost(self) -> float:
        return self.redirect_paid + self.leakage

    @property
    def total_cost(self) -> float:
        return self.haul_cost + self.incentive_cost

    @property
    def recovered_value(self) -> float:
        return self.recovered_days * self.value_per_day

    @property
    def side_effect_value(self) -> float:
        return self.side_effect_days * self.value_per_day

    @property
    def net(self) -> float:
        return self.recovered_value - self.total_cost - self.side_effect_value

    @property
    def cost_per_recovered_day(self) -> float | None:
        return self.total_cost / self.recovered_days if self.recovered_days > 1e-9 else None

    def reason(self) -> str:
        if self.name == DO_NOTHING:
            return "Do nothing: no option recovers more value than it costs."
        parts = []
        if self.haul_from:
            n = self.trucks_hauled
            noun = ("pickup" if self.truck_class == "pickup" else f"{self.truck_class} truck") + ("s" if n != 1 else "")
            src = ", ".join(f"{k} from {b} ({mi:.0f} mi)" for b, k, mi, _ in self.haul_from)
            parts.append(f"haul {n} {noun} ({src}) for ${self.haul_cost:,.0f}, arriving day {self.lead_days}")
        if self.incentive > 0:
            src = "/".join(self.redirected_from) or "nowhere"
            parts.append(f"offer a ${self.incentive:.0f} return incentive, redirecting "
                         f"{self.redirected_per_day:.2f} trucks/day from {src} "
                         f"(${self.redirect_paid:,.0f} paid, plus ${self.leakage:,.0f} leakage "
                         f"to renters who would have returned here anyway)")
        action = "; ".join(parts)
        cpd = self.cost_per_recovered_day
        side = f" - ${self.side_effect_value:,.0f} lost elsewhere" if self.side_effect_days > 1e-9 else ""
        return (action[0].upper() + action[1:] + ". "
                f"Recovers {self.recovered_days:.1f} rental days x ${self.value_per_day:,.0f} = "
                f"${self.recovered_value:,.0f}, minus ${self.total_cost:,.0f} cost{side} = "
                f"net ${self.net:,.0f} vs doing nothing"
                + (f" (${cpd:,.0f} per recovered day)." if cpd is not None else "."))


@dataclass
class Decision:
    branch_id: str
    truck_class: str
    lost_days: float          # baseline, under the network state when decided
    value_at_risk: float
    options: dict             # option name -> best Option of that type (or None)
    chosen: Option
    notes: dict = field(default_factory=dict)   # option name -> why it is not feasible ("n/a")
    blockers: dict = field(default_factory=dict)  # haul / pricing -> same reason, in full words

    @property
    def none_feasible(self) -> bool:
        """Every option except doing nothing is impossible (not just unprofitable)."""
        return all(self.options[n] is None for n in (HAUL_ONLY, PRICING, HYBRID))

    @property
    def recommended(self) -> str:
        return "none feasible" if self.none_feasible else self.chosen.name

    def reason(self) -> str:
        if self.none_feasible:
            why = " and ".join(self.blockers[n] for n in (HAUL_ONLY, PRICING) if n in self.blockers)
            return (f"No feasible option: {why}. Moving existing trucks can't fix this; "
                    f"it needs directional pricing or more trucks here.")
        return self.chosen.reason()


@dataclass
class Plan:
    decisions: list = field(default_factory=list)
    excluded: list = field(default_factory=list)   # human-readable flags
    rows: pd.DataFrame | None = None               # per branch x class, before and after
    paths: dict = field(default_factory=dict)      # (branch, class) -> demand, before, after arrays
    assumptions: Assumptions | None = None

    @property
    def actions(self) -> list:
        return [d for d in self.decisions if d.chosen.name != DO_NOTHING]

    @property
    def total_net(self) -> float:
        return sum(d.chosen.net for d in self.decisions)


# ---------------------------------------------------------------- projection

def project(stock: float, demand, flow: float, horizon: int = 14, delta=None) -> np.ndarray:
    """Daily stock path. demand may be a number or a per-day array; delta = trucks added (+)
    or removed (-) at the start of each day."""
    demand = np.broadcast_to(np.asarray(demand, dtype=float), (horizon,))
    delta = np.zeros(horizon) if delta is None else np.asarray(delta, dtype=float)
    path = np.empty(horizon)
    cur = max(0.0, stock + delta[0])
    path[0] = cur
    for t in range(1, horizon):
        cur = max(0.0, cur + flow + delta[t])
        path[t] = cur
    return path


def lost_days(path: np.ndarray, demand) -> float:
    return float(np.maximum(0.0, np.asarray(demand) - path).sum())


def idle_days(path: np.ndarray, demand) -> float:
    return float(np.maximum(0.0, path - np.asarray(demand)).sum())


# ---------------------------------------------------------------- planning

class _Network:
    """Valid rows plus the changes decided so far (per-day deltas, remaining redirect pool)."""

    def __init__(self, fleet: pd.DataFrame, a: Assumptions):
        self.h = a.horizon_days
        self.rows = {}
        for _, r in fleet.iterrows():
            key = (r.branch_id, r.truck_class)
            value = (a.rental_day_value or {}).get(r.truck_class, r.rental_day_value)
            self.rows[key] = dict(
                row=r, value=float(value), demand=daily_demand_series(r, self.h),
                delta=np.zeros(self.h),
                inflow=float(r.one_way_volume_out + r.net_one_way_flow),
            )
            self.rows[key]["pool"] = self.rows[key]["inflow"] if r.net_one_way_flow > 0 else 0.0

    def path(self, key, delta=None) -> np.ndarray:
        s = self.rows[key]
        d = s["delta"] if delta is None else delta
        return project(float(s["row"].on_hand), s["demand"], float(s["row"].net_one_way_flow), self.h, d)

    def lost(self, key, delta=None) -> float:
        return lost_days(self.path(key, delta), self.rows[key]["demand"])

    def spare(self, key) -> int:
        """Trucks that can leave today without the branch going short on any day."""
        s = self.rows[key]
        return max(0, math.floor(float(np.min(self.path(key) - s["demand"])) + 1e-9))

    def miles(self, a, b) -> float:
        ra, rb = self.rows[a]["row"], self.rows[b]["row"]
        return float(math.hypot(ra.x_miles - rb.x_miles, ra.y_miles - rb.y_miles))


def _validate(fleet: pd.DataFrame) -> tuple[pd.DataFrame, list]:
    bad = fleet[REQUIRED].isna().any(axis=1)
    bad |= fleet.on_hand < 0
    bad |= fleet.daily_demand < 0
    bad |= (fleet.one_way_volume_out + fleet.net_one_way_flow) < 0
    flags = []
    for _, r in fleet[bad].iterrows():
        missing = [c for c in REQUIRED if pd.isna(r[c])]
        why = f"missing {', '.join(missing)}" if missing else "inconsistent values"
        flags.append(f"{r.branch_id} {r.truck_class}: {why}. Not planned, not used as a donor; "
                     f"held for human review.")
    return fleet[~bad].reset_index(drop=True), flags


def _pricing_blocker(net: _Network, key, a: Assumptions) -> str | None:
    """Why pricing can't redirect anything to this branch, or None if it can."""
    near = [d for d, sd in net.rows.items()
            if d[1] == key[1] and d != key and sd["row"].net_one_way_flow > 0
            and net.miles(key, d) <= a.max_redirect_miles]
    if not near:
        return f"no surplus branch within {a.max_redirect_miles:g} mi"
    if all(net.rows[d]["pool"] <= 1e-9 for d in near):
        return "nearby surplus already redirected elsewhere"
    return None


def _evaluate(net: _Network, key, k: int, incentive: float, a: Assumptions, haul: dict) -> Option | None:
    branch, cls = key
    s = net.rows[key]
    h = net.h
    opt = Option(name="", truck_class=cls, target=branch, value_per_day=s["value"], incentive=incentive)
    delta = s["delta"].copy()
    side_deltas = {}

    # Haul: nearest donors first, each only up to its spare trucks.
    if k > 0:
        donors = sorted((d for d in net.rows if d[1] == cls and d != key),
                        key=lambda d: net.miles(key, d))
        need = k
        for d in donors:
            take = min(need, net.spare(d))
            if take <= 0:
                continue
            mi = net.miles(key, d)
            cost, lead = haul_cost(cls, mi, take, haul)
            opt.haul_from.append((d[0], take, mi, cost))
            opt.haul_cost += cost
            opt.lead_days = max(opt.lead_days, lead)
            dd = net.rows[d]["delta"].copy()
            dd[0] -= take
            side_deltas[d] = dd
            need -= take
            if need == 0:
                break
        if need > 0:
            return None  # not enough spare trucks in the network for k
        if opt.lead_days < h:
            delta[opt.lead_days] += k

    # Pricing: redirect a share of one-way returns that would land at surplus branches.
    start = min(a.pricing_start_day, h)
    active = h - start
    if incentive > 0 and _pricing_blocker(net, key, a):
        return None  # nothing to redirect: pricing would only pay leakage, so it is not an option
    if incentive > 0 and active > 0:
        opt.redirect_rate = min(a.max_redirect_rate, a.elasticity_per_dollar * incentive)
        for d, sd in net.rows.items():
            if d[1] != cls or d == key or sd["pool"] <= 0:
                continue
            if net.miles(key, d) > a.max_redirect_miles:
                continue  # too far: a renter won't return 20+ miles from where they're going
            per_day = opt.redirect_rate * sd["pool"]
            opt.redirected_from[d[0]] = per_day
            dd = side_deltas.get(d, sd["delta"].copy())
            dd[start:] -= per_day
            side_deltas[d] = dd
        delta[start:] += opt.redirected_per_day
        opt.redirect_paid = incentive * opt.redirected_per_day * active
        opt.leakage = incentive * max(0.0, s["inflow"]) * active

    for d, dd in side_deltas.items():
        opt.side_effect_days += max(0.0, net.lost(d, dd) - net.lost(d))
    opt.recovered_days = net.lost(key) - net.lost(key, delta)
    opt._delta, opt._side = delta, side_deltas
    opt.name = (HYBRID if k > 0 and incentive > 0 else HAUL_ONLY if k > 0
                else PRICING if incentive > 0 else DO_NOTHING)
    return opt


def _apply(net: _Network, key, opt: Option) -> None:
    net.rows[key]["delta"] = opt._delta
    for d, dd in opt._side.items():
        net.rows[d]["delta"] = dd
    for b, per_day in opt.redirected_from.items():
        net.rows[(b, key[1])]["pool"] -= per_day


def plan_rebalancing(fleet: pd.DataFrame, a: Assumptions | None = None) -> Plan:
    a = a or Assumptions()
    haul = a.haul or HAUL
    valid, flags = _validate(fleet)
    net = _Network(valid, a)
    plan = Plan(excluded=flags, assumptions=a)
    before = {k: net.path(k) for k in net.rows}

    at_risk = sorted(((net.lost(k) * s["value"], k) for k, s in net.rows.items() if net.lost(k) > 1e-9),
                     reverse=True)
    incentives = [i for i in a.incentive_levels if i <= a.max_incentive]
    for _, key in at_risk:
        lost_now = net.lost(key)
        if lost_now <= 1e-9:
            continue
        shortfall = math.ceil(float(np.max(net.rows[key]["demand"] - net.path(key))) - 1e-9)
        best = {n: None for n in OPTION_NAMES}
        for k in range(0, max(0, shortfall) + 1):
            for i in incentives:
                opt = _evaluate(net, key, k, i, a, haul)
                if opt is None:
                    continue
                if best[opt.name] is None or opt.net > best[opt.name].net:
                    best[opt.name] = opt
        notes, blockers = {}, {}
        blocker = _pricing_blocker(net, key, a)
        if blocker:
            notes[PRICING] = notes[HYBRID] = blocker
            blockers[PRICING] = (f"no surplus branch within {a.max_redirect_miles:g} miles"
                                 if blocker.startswith("no surplus") else
                                 "nearby surplus returns already redirected elsewhere")
        if best[HAUL_ONLY] is None:
            notes[HAUL_ONLY] = "no spare trucks at donors"
            notes.setdefault(HYBRID, notes[HAUL_ONLY])
            blockers[HAUL_ONLY] = "no spare trucks left"
        chosen = best[DO_NOTHING]
        for n in (HAUL_ONLY, PRICING, HYBRID):
            o = best[n]
            if o is not None and o.net > a.min_net_value and o.net > chosen.net:
                chosen = o
        if chosen.name != DO_NOTHING:
            _apply(net, key, chosen)
        s = net.rows[key]
        plan.decisions.append(Decision(key[0], key[1], lost_now, lost_now * s["value"], best, chosen,
                                       notes, blockers))

    out = []
    for k, s in net.rows.items():
        b, after = before[k], net.path(k)
        plan.paths[k] = dict(demand=s["demand"], before=b, after=after)
        out.append(dict(
            branch_id=k[0], truck_class=k[1], rental_day_value=s["value"],
            lost_before=lost_days(b, s["demand"]), lost_after=lost_days(after, s["demand"]),
            idle_before=idle_days(b, s["demand"]), idle_after=idle_days(after, s["demand"]),
            served_before=float(np.minimum(b, s["demand"]).sum()),
            served_after=float(np.minimum(after, s["demand"]).sum()),
            truck_days_before=float(b.sum()), truck_days_after=float(after.sum()),
        ))
    plan.rows = pd.DataFrame(out)
    return plan


# ---------------------------------------------------------------- views

def options_table(plan: Plan) -> pd.DataFrame:
    """One row per imbalance with the four options side by side."""
    recs = []
    for d in plan.decisions:
        r = dict(branch=d.branch_id, truck_class=d.truck_class, lost_days=round(d.lost_days, 1),
                 value_at_risk=round(d.value_at_risk), recommended=d.recommended,
                 net=round(d.chosen.net),
                 cost_per_recovered_day=(round(d.chosen.cost_per_recovered_day, 1)
                                         if d.chosen.cost_per_recovered_day is not None else None))
        for n in (HAUL_ONLY, PRICING, HYBRID):
            o = d.options[n]
            r[f"net_{n}"] = round(o.net) if o is not None else None
        # Haul + pricing is n/a whenever either part is, so only the two parts need a reason.
        r["not_available"] = "; ".join(f"{n}: {d.notes[n]}" for n in (HAUL_ONLY, PRICING)
                                       if d.options[n] is None and n in d.notes)
        recs.append(r)
    return pd.DataFrame(recs)


def branch_scorecard(plan: Plan, network_credit: bool) -> pd.DataFrame:
    """What the plan does to each branch's own numbers.

    Revenue = rental days served x rental-day value. Utilization = rental days served / truck-days
    on the lot, before and after the plan. A return incentive is a discount at the
    receiving branch, so it comes out of that branch's revenue. Haul cost sits with HQ.
    With network_credit, branches whose trucks were hauled or redirected away are credited
    credit_share of the value those trucks recovered, paid by the receiving branch: an internal
    transfer, so the network total is unchanged.
    """
    a = plan.assumptions or Assumptions()
    rows = plan.rows.assign(rev_before=lambda x: x.served_before * x.rental_day_value,
                            rev_after=lambda x: x.served_after * x.rental_day_value)
    sc = rows.groupby("branch_id", sort=False).agg(
        lost_days_before=("lost_before", "sum"), lost_days_after=("lost_after", "sum"),
        revenue_before=("rev_before", "sum"), revenue_after=("rev_after", "sum"),
        served_before=("served_before", "sum"), served_after=("served_after", "sum"),
        truck_days_before=("truck_days_before", "sum"), truck_days_after=("truck_days_after", "sum"),
    ).reset_index()
    # Utilization = rental days served / truck-days on the lot. Giving away idle trucks raises it.
    sc["utilization_before"] = (sc.served_before / sc.truck_days_before.where(sc.truck_days_before > 0))
    sc["utilization_after"] = (sc.served_after / sc.truck_days_after.where(sc.truck_days_after > 0))
    sc = sc.drop(columns=["served_before", "served_after", "truck_days_before", "truck_days_after"])
    for col in ("trucks_hauled_out", "trucks_hauled_in", "incentive_cost", "network_credit"):
        sc[col] = 0.0
    idx = {b: i for i, b in enumerate(sc.branch_id)}
    h = a.horizon_days
    for d in plan.actions:
        o = d.chosen
        sc.loc[idx[o.target], "incentive_cost"] += o.incentive_cost
        sc.loc[idx[o.target], "trucks_hauled_in"] += o.trucks_hauled
        weights = {}
        for b, k, _, _ in o.haul_from:
            sc.loc[idx[b], "trucks_hauled_out"] += k
            weights[b] = weights.get(b, 0.0) + k * max(0, h - o.lead_days)
        for b, per_day in o.redirected_from.items():
            weights[b] = weights.get(b, 0.0) + per_day * max(0, h - a.pricing_start_day)
        total = sum(weights.values())
        if network_credit and total > 0:
            pot = a.credit_share * o.recovered_value
            for b, w in weights.items():
                sc.loc[idx[b], "network_credit"] += pot * w / total
            sc.loc[idx[o.target], "network_credit"] -= pot
    sc["score_change"] = (sc.revenue_after - sc.revenue_before - sc.incentive_cost + sc.network_credit)
    return sc.round(1).assign(utilization_before=sc.utilization_before.round(3),
                              utilization_after=sc.utilization_after.round(3))


def sensitivity(scenario: str, miles_values, base: Assumptions | None = None) -> pd.DataFrame:
    """Total net and option mix for a scenario at several redirect-distance limits."""
    from dataclasses import replace

    from data import make_fleet
    base = base or Assumptions()
    out = []
    for m in miles_values:
        p = plan_rebalancing(make_fleet(scenario), replace(base, max_redirect_miles=m))
        counts = {n: sum(d.chosen.name == n for d in p.decisions) for n in OPTION_NAMES}
        r = p.rows
        out.append(dict(max_redirect_miles=m, total_net=round(p.total_net),
                        lost_days_recovered=round(float((r.lost_before - r.lost_after).sum()), 1),
                        **counts,
                        mix=", ".join(f"{d.branch_id} {d.truck_class}: {d.chosen.name}" for d in p.decisions)))
    return pd.DataFrame(out)


if __name__ == "__main__":
    import argparse

    from data import SCENARIOS, make_fleet
    ap = argparse.ArgumentParser(description="Print the rebalancing plan for every scenario.")
    ap.add_argument("--miles", type=float, default=Assumptions.max_redirect_miles,
                    help="max redirect distance in miles (default %(default)s)")
    ap.add_argument("--sensitivity", type=float, nargs="+", metavar="MILES",
                    help="instead: chronic_drain total net and option mix at each of these distances")
    args = ap.parse_args()
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    pd.set_option("display.max_colwidth", 120)
    if args.sensitivity:
        print(sensitivity("chronic_drain", args.sensitivity).to_string(index=False))
        raise SystemExit
    for sc in SCENARIOS:
        p = plan_rebalancing(make_fleet(sc), Assumptions(max_redirect_miles=args.miles))
        print(f"\n=== {sc} (max redirect {args.miles:g} mi): {len(p.actions)} action(s), "
              f"total net ${p.total_net:,.0f}")
        for f in p.excluded:
            print("  FLAG", f)
        if p.decisions:
            print(options_table(p).to_string(index=False))
        for d in p.decisions:
            print(f"  {d.branch_id} {d.truck_class}: {d.reason()}")
        print(branch_scorecard(p, network_credit=True).to_string(index=False))
