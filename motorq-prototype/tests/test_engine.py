import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from data import make_branches
from engine import Assumptions, _p_demand_exceeds, plan_moves


def test_probability_bounds():
    assert _p_demand_exceeds(10, 10, 2) == 0.5
    assert _p_demand_exceeds(0, 50, 1) > 0.99
    assert _p_demand_exceeds(100, 50, 1) < 0.01


def test_imbalanced_scenario_recommends_moves():
    plan = plan_moves(make_branches(scenario="imbalanced"))
    assert plan.moves and plan.total_net > 0


def test_every_move_clears_minimum():
    a = Assumptions(min_net_per_move=75)
    plan = plan_moves(make_branches(scenario="imbalanced"), a)
    assert all(m.net >= 75 for m in plan.moves)


def test_balanced_scenario_does_little():
    balanced = plan_moves(make_branches(scenario="balanced"))
    imbalanced = plan_moves(make_branches(scenario="imbalanced"))
    assert len(balanced.moves) <= 5
    assert balanced.total_net < 0.1 * imbalanced.total_net


def test_expensive_transfers_do_nothing():
    plan = plan_moves(make_branches(scenario="imbalanced"), Assumptions(fixed_move_cost=5000))
    assert plan.moves == []


def test_missing_forecast_is_excluded_not_guessed():
    plan = plan_moves(make_branches(scenario="noisy"))
    assert any("STM" in e for e in plan.excluded)
    assert all("STM" not in (m.from_id, m.to_id) for m in plan.moves)


def test_capacity_respected():
    plan = plan_moves(make_branches(scenario="imbalanced"), Assumptions(max_moves=3))
    assert len(plan.moves) <= 3
