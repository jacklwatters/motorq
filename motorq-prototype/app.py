"""Streamlit UI. Presentation only: all decisions come from engine.py.

Run:  streamlit run app.py
"""
import plotly.express as px
import streamlit as st

from data import make_branches
from engine import Assumptions, branch_impact, plan_moves, summarize

st.set_page_config(page_title="Fleet Rebalancing Advisor", layout="wide")
st.title("Fleet Rebalancing Advisor")
st.caption("Prototype. All data is synthetic and illustrative.")

with st.sidebar:
    st.header("Scenario")
    scenario = st.selectbox("Data scenario", ["imbalanced", "balanced", "noisy"])
    st.header("Assumptions")
    a = Assumptions(
        horizon_days=st.slider("Planning horizon (days)", 1, 14, 7),
        min_net_per_move=st.number_input("Minimum net value per move ($)", 0, 500, 50, step=10),
        max_moves=st.slider("Transfer capacity (moves)", 0, 100, 40),
        forecast_trust=st.slider("Forecast uncertainty multiplier", 0.5, 3.0, 1.0, 0.1,
                                 help="Raise this if forecasts have been unreliable"),
        per_km_cost=st.number_input("Transfer cost per km ($)", 0.0, 10.0, 1.6, 0.1),
        fixed_move_cost=st.number_input("Fixed cost per move ($)", 0.0, 500.0, 45.0, 5.0),
    )

branches = make_branches(scenario=scenario)
plan = plan_moves(branches, a)
lanes = summarize(plan)
impact = branch_impact(branches, plan)

# 1. What's happening
st.subheader("1. What's happening")
view = branches.assign(gap=branches.forecast_daily_demand - branches.fleet)
c1, c2, c3 = st.columns(3)
c1.metric("Vehicles", int(branches.fleet.sum()))
c2.metric("Branches short of vehicles", int((view.gap > 0).sum()))
c3.metric("Idle vehicles (forecast)", int(view.gap.clip(upper=0).abs().sum()))
st.plotly_chart(px.bar(view, x="branch_id", y=["fleet", "forecast_daily_demand"], barmode="group",
                       labels={"value": "vehicles / daily rentals", "branch_id": "branch"}),
                width="stretch")

# 2. What should we do
st.subheader("2. What should we do")
if plan.moves:
    st.success(f"Move {len(plan.moves)} vehicles across {len(lanes)} lanes. "
               f"Expected net value ${plan.total_net:,.0f} over {a.horizon_days} days vs. doing nothing.")
    st.dataframe(lanes.style.format({c: "${:,.0f}" for c in ["gain", "loss", "cost", "net"]}),
                 width="stretch")
else:
    st.info("Recommendation: do nothing. No move clears the minimum net value under these assumptions.")
for note in plan.excluded:
    st.warning(note)

# 3. Why, and who it affects
st.subheader("3. Why, and who it affects")
for m in plan.moves[:5]:
    st.write("- " + m.reason())
st.dataframe(impact.style.format({"revenue_change": "${:,.0f}"}), width="stretch")
st.caption("Branch managers measured on local revenue lose vehicles here. "
           "The plan is network-positive; incentives may need to credit donating branches.")

st.subheader("Approval")
approved = st.multiselect("Approve lanes for dispatch",
                          [f"{r['from']} to {r['to']} ({r['vehicles']})" for _, r in lanes.iterrows()])
st.write(f"{len(approved)} lane(s) approved. Nothing is dispatched without approval.")
