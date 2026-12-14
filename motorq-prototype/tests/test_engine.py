import copy
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data import HAUL, SCENARIOS, make_fleet
from engine import (DO_NOTHING, HAUL_ONLY, HYBRID, PRICING, Assumptions, branch_scorecard,
                    lost_days, plan_rebalancing, project)


def _plan(scenario, **kw):
    return plan_rebalancing(make_fleet(scenario), Assumptions(**kw))


# ---------------------------------------------------------------- projection

def test_projection_drains_and_floors_at_zero():
    path = project(stock=5, demand=4, flow=-2, horizon=5)
    assert list(path) == [5, 3, 1, 0, 0]
    assert lost_days(path, 4) == pytest.approx(0 + 1 + 3 + 4 + 4)


def test_projection_applies_arrivals_on_their_day():
    delta = np.zeros(4)
    delta[2] = 3
    assert list(project(stock=2, demand=2, flow=0, horizon=4, delta=delta)) == [2, 2, 5, 5]


# ---------------------------------------------------------------- scenario behaviour

def test_chronic_drain_prefers_pricing_or_hybrid():
    plan = _plan("chronic_drain")
    assert plan.actions
    assert all(d.chosen.name in (PRICING, HYBRID) for d in plan.actions)


def test_acute_spike_prefers_haul():
    plan = _plan("acute_spike")
    assert plan.actions
    assert all(d.chosen.name == HAUL_ONLY for d in plan.actions)


def test_balanced_does_nothing():
    plan = _plan("balanced")
    assert plan.actions == [] and plan.total_net == 0


def test_expensive_haul_and_no_price_response_does_nothing():
    haul = copy.deepcopy(HAUL)
    for mode in haul.values():
        mode["fixed"] = 100_000.0
    plan = _plan("chronic_drain", elasticity_per_dollar=0.0, haul=haul)
    assert plan.decisions, "shortages should still be detected"
    assert all(d.chosen.name == DO_NOTHING for d in plan.decisions)


# ---------------------------------------------------------------- safety

@pytest.mark.parametrize("scenario", SCENARIOS)
def test_donor_and_surplus_branches_never_go_short(scenario):
    plan = _plan(scenario)
    rows = plan.rows.set_index(["branch_id", "truck_class"])
    for d in plan.actions:
        sources = {b for b, *_ in d.chosen.haul_from} | set(d.chosen.redirected_from)
        for b in sources:
            r = rows.loc[(b, d.truck_class)]
            assert r.lost_after <= r.lost_before + 1e-9
        assert d.chosen.side_effect_days == pytest.approx(0)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_haul_never_takes_more_than_a_donor_can_spare(scenario):
    """Checked for every option considered, not just the chosen one: the spare-truck rule
    must hold on its own, not only because a shortage would lower an option's net."""
    a = Assumptions()
    fleet = make_fleet(scenario).set_index(["branch_id", "truck_class"])
    for d in plan_rebalancing(make_fleet(scenario), a).decisions:
        for o in d.options.values():
            for b, k, _, _ in (o.haul_from if o else []):
                r = fleet.loc[(b, d.truck_class)]
                path = project(r.on_hand, r.daily_demand, r.net_one_way_flow, a.horizon_days)
                assert k <= int(np.floor(np.min(path - r.daily_demand) + 1e-9))


def test_redirect_pool_is_not_double_counted():
    plan = _plan("chronic_drain")
    fleet = make_fleet("chronic_drain")
    for cls in ("pickup", "box", "moving"):
        for b in ("NOR", "EXR"):
            r = fleet[(fleet.branch_id == b) & (fleet.truck_class == cls)].iloc[0]
            inflow = r.one_way_volume_out + r.net_one_way_flow
            taken = sum(d.chosen.redirected_from.get(b, 0) for d in plan.actions if d.truck_class == cls)
            assert taken <= inflow + 1e-9


def test_missing_data_is_excluded_not_guessed():
    plan = _plan("missing_data")
    assert sum("LAK" in f for f in plan.excluded) == 3
    assert "LAK" not in set(plan.rows.branch_id)
    for d in plan.decisions:
        assert d.branch_id != "LAK"
        assert all(b != "LAK" for b, *_ in d.chosen.haul_from)
        assert "LAK" not in d.chosen.redirected_from


# ---------------------------------------------------------------- arithmetic

@pytest.mark.parametrize("scenario", SCENARIOS)
def test_net_is_recovered_value_minus_all_costs(scenario):
    for d in _plan(scenario).decisions:
        for o in d.options.values():
            if o is None:
                continue
            expected = (o.recovered_days * o.value_per_day - o.haul_cost - o.redirect_paid
                        - o.leakage - o.side_effect_days * o.value_per_day)
            assert o.net == pytest.approx(expected)


def test_incentive_cost_includes_leakage():
    a = Assumptions()
    plan = plan_rebalancing(make_fleet("chronic_drain"), a)
    d = next(d for d in plan.actions if d.chosen.incentive > 0)
    o = d.chosen
    r = make_fleet("chronic_drain").set_index(["branch_id", "truck_class"]).loc[(d.branch_id, d.truck_class)]
    active = a.horizon_days - a.pricing_start_day
    assert o.leakage == pytest.approx(o.incentive * (r.one_way_volume_out + r.net_one_way_flow) * active)
    assert o.redirect_paid == pytest.approx(o.incentive * o.redirected_per_day * active)


def test_chosen_option_beats_every_alternative():
    for d in _plan("chronic_drain").decisions:
        for o in d.options.values():
            if o is not None:
                assert d.chosen.net >= o.net - 1e-9 or o.net <= 0


def test_network_credit_is_an_internal_transfer():
    plan = _plan("chronic_drain")
    with_credit = branch_scorecard(plan, network_credit=True)
    without = branch_scorecard(plan, network_credit=False)
    assert with_credit.network_credit.sum() == pytest.approx(0, abs=1)
    assert with_credit.score_change.sum() == pytest.approx(without.score_change.sum(), abs=1)
    assert (without.network_credit == 0).all()
    donors = with_credit[with_credit.branch_id.isin(["NOR", "EXR"])]
    assert (donors.network_credit > 0).all()


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_donor_utilization_does_not_fall(scenario):
    """Giving away spare trucks (hauled or redirected) must not lower a donor's utilization:
    it serves the same rental days from fewer truck-days."""
    plan = _plan(scenario)
    sc = branch_scorecard(plan, network_credit=False).set_index("branch_id")
    targets = {d.branch_id for d in plan.actions}
    donors = {b for d in plan.actions for b, *_ in d.chosen.haul_from}
    donors |= {b for d in plan.actions for b in d.chosen.redirected_from}
    donors -= targets
    if scenario != "balanced":
        assert donors, "scenario should have at least one donor"
    for b in donors:
        assert sc.loc[b, "utilization_after"] >= sc.loc[b, "utilization_before"] - 1e-9
        assert sc.loc[b, "revenue_after"] == pytest.approx(sc.loc[b, "revenue_before"])


def test_data_is_reproducible():
    assert make_fleet("chronic_drain").equals(make_fleet("chronic_drain"))
