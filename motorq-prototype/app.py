"""Streamlit UI. Presentation only: every decision and number comes from engine.py.

Run:  streamlit run app.py
"""
import copy

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from data import CLASSES, HAUL, RENTAL_DAY_VALUE, SCENARIOS, make_fleet
from engine import (DO_NOTHING, HAUL_ONLY, HYBRID, PRICING, Assumptions, branch_scorecard,
                    options_table, plan_rebalancing)

SCENARIO_LABELS = {
    "chronic_drain": "Chronic drain: one-way moves empty the city branches",
    "acute_spike": "Acute spike: move-out week at University District",
    "balanced": "Balanced: supply matches demand",
    "missing_data": "Missing data: Lakeside's one-way feed is down",
}

st.set_page_config(page_title="Truck Rebalancing Advisor", layout="wide")
st.title("Truck Rebalancing Advisor")
st.caption("Prototype. **All data is SYNTHETIC** and illustrative. Compares hauling, pricing, "
           "both, or doing nothing on one measure: rental-day value recovered, net of cost.")

# ---------------------------------------------------------------- sidebar: assumptions
with st.sidebar:
    st.header("Scenario")
    label = st.selectbox("Data scenario", [SCENARIO_LABELS[s] for s in SCENARIOS])
    scenario = {v: k for k, v in SCENARIO_LABELS.items()}[label]
    horizon = st.slider("Planning horizon (days)", 7, 28, 14)

    st.header("Rental-day value ($)")
    values = {c: st.number_input(c.capitalize(), 0.0, 500.0, RENTAL_DAY_VALUE[c], 5.0, key=f"v_{c}")
              for c in CLASSES}

    st.header("Haul cost")
    haul = copy.deepcopy(HAUL)
    st.caption("Box and moving trucks: staff drive one at a time, arrive next day.")
    haul["driven"]["fixed"] = st.number_input("Driven: fixed per truck ($)", 0.0, 5000.0, 75.0, 5.0)
    haul["driven"]["per_mile"] = st.number_input("Driven: per mile ($)", 0.0, 20.0, 1.2, 0.1)
    st.caption("Pickups: car-hauler, up to 5 per load, arrive in 2 days.")
    haul["hauler"]["fixed"] = st.number_input("Car-hauler: fixed per load ($)", 0.0, 10000.0, 400.0, 25.0)
    haul["hauler"]["per_mile"] = st.number_input("Car-hauler: per mile ($)", 0.0, 50.0, 3.0, 0.5)

    st.header("Pricing response")
    elasticity = st.slider("Renters redirected per $1 of incentive (%)", 0.0, 3.0, 1.0, 0.1,
                           help="ASSUMPTION. 1% per $ means a $20 incentive redirects 20% of "
                                "one-way renters headed to oversupplied branches.") / 100
    max_redirect = st.slider("Cap on share redirected (%)", 0, 100, 40, 5) / 100
    max_incentive = st.select_slider("Max incentive per return ($)", [0, 10, 20, 30, 40], 40)

    st.header("Branch incentives")
    network_credit = st.toggle("Credit donating branches", value=True,
                               help="Branches whose trucks are hauled or redirected away are credited "
                                    "a share of the value those trucks earn elsewhere.")
    credit_share = st.slider("Share of recovered value credited (%)", 0, 100, 50, 5) / 100

a = Assumptions(horizon_days=horizon, elasticity_per_dollar=elasticity, max_redirect_rate=max_redirect,
                max_incentive=max_incentive, rental_day_value=values, haul=haul, credit_share=credit_share)
fleet = make_fleet(scenario)
plan = plan_rebalancing(fleet, a)
rows = plan.rows
opts = options_table(plan)
money = "${:,.0f}"

# ---------------------------------------------------------------- 1. what's happening
st.subheader("1. What's happening")
at_risk = float((rows.lost_before * rows.rental_day_value).sum())
idle = float(rows.idle_before.sum())
c1, c2, c3, c4 = st.columns(4)
c1.metric("Trucks in network", int(fleet.on_hand.sum()))
c2.metric(f"Lost rental days, next {horizon} days", f"{rows.lost_before.sum():,.0f}")
c3.metric("Revenue at risk if we do nothing", money.format(at_risk))
c4.metric("Idle truck-days", f"{idle:,.0f}")

h1, h2 = st.columns(2)
for col, metric, title, scale in ((h1, "lost_before", "Lost rental days (shortage)", "Reds"),
                                  (h2, "idle_before", "Idle truck-days (surplus)", "Blues")):
    grid = rows.pivot(index="branch_id", columns="truck_class", values=metric).reindex(columns=CLASSES)
    fig = px.imshow(grid.round(0), text_auto=True, color_continuous_scale=scale, aspect="auto",
                    labels=dict(x="truck class", y="branch", color="days"), title=title)
    fig.update_layout(height=320, margin=dict(t=40, b=10))
    col.plotly_chart(fig)
flows = fleet.pivot(index="branch_id", columns="truck_class", values="net_one_way_flow").reindex(columns=CLASSES)
with st.expander("Net one-way flow (trucks/day, + piling up / - draining)"):
    st.dataframe(flows, width="stretch")
for flag in plan.excluded:
    st.warning(flag)

# ---------------------------------------------------------------- 2. what to do
st.subheader("2. What to do")
if plan.actions:
    st.success(f"{len(plan.actions)} action(s). Expected net value **{money.format(plan.total_net)}** over "
               f"{horizon} days vs. doing nothing, recovering "
               f"{(rows.lost_before - rows.lost_after).sum():,.0f} of {rows.lost_before.sum():,.0f} "
               f"lost rental days.")
elif plan.decisions:
    st.info("Recommendation: **do nothing**. Shortages exist, but no option recovers more than it costs "
            "under these assumptions.")
else:
    st.info("Recommendation: **do nothing**. No branch is heading for a shortage.")

if not opts.empty:
    show = opts.rename(columns={
        "truck_class": "class", "lost_days": "lost days", "value_at_risk": "at risk",
        "net": "net (chosen)", "cost_per_recovered_day": "cost / recovered day",
        f"net_{HAUL_ONLY}": "net: haul", f"net_{PRICING}": "net: pricing", f"net_{HYBRID}": "net: both"})
    show.insert(5, "net: do nothing", 0)

    def _highlight(r):
        pick = {HAUL_ONLY: "net: haul", PRICING: "net: pricing", HYBRID: "net: both",
                DO_NOTHING: "net: do nothing"}[r.recommended]
        return ["background-color: rgba(46,160,67,0.25)" if c == pick else "" for c in r.index]

    st.dataframe(show.style.apply(_highlight, axis=1).format(
        {c: money for c in ["at risk", "net (chosen)", "net: do nothing", "net: haul", "net: pricing", "net: both"]}
        | {"cost / recovered day": money, "lost days": "{:.1f}"}, na_rep="n/a"),
        width="stretch", hide_index=True)
    st.caption("Four options side by side for each shortage; the recommended one is highlighted. "
               "'n/a' means the option is not feasible (e.g. no spare trucks nearby).")

# ---------------------------------------------------------------- 3. why
st.subheader("3. Why")
for d in plan.decisions:
    st.markdown(f"**{d.branch_id} {d.truck_class}** ({d.lost_days:.1f} lost days, "
                f"{money.format(d.value_at_risk)} at risk): {d.chosen.reason()}")
if plan.decisions:
    keys = {f"{d.branch_id} {d.truck_class}": (d.branch_id, d.truck_class) for d in plan.decisions}
    pick = st.selectbox("Stock projection for", list(keys))
    p = plan.paths[keys[pick]]
    days = list(range(horizon))
    fig = go.Figure()
    fig.add_scatter(x=days, y=p["demand"], name="demand", line=dict(dash="dot", color="gray"))
    fig.add_scatter(x=days, y=p["before"], name="stock if we do nothing", line=dict(color="#d62728"))
    fig.add_scatter(x=days, y=p["after"], name="stock with plan", line=dict(color="#2ca02c"))
    fig.update_layout(height=320, xaxis_title="day", yaxis_title="trucks", margin=dict(t=20, b=10))
    st.plotly_chart(fig)
    st.caption("Gap below the demand line = lost rental days. Pricing bends the slope (fixes the flow); "
               "hauling steps the line up (fixes the stock).")

# ---------------------------------------------------------------- 4. who it affects
st.subheader("4. Who it affects")
st.caption("Each branch's own numbers. A return incentive is a discount at the receiving branch; haul "
           "cost sits with HQ. The credit is an internal transfer: it changes who gets credit, "
           "not the company total.")
fmt = {c: money for c in ["revenue_before", "revenue_after", "incentive_cost", "network_credit", "score_change"]}
fmt |= {c: "{:.0f}" for c in ["lost_days_before", "lost_days_after", "trucks_hauled_out", "trucks_hauled_in"]}
s_with = branch_scorecard(plan, network_credit=True)
s_without = branch_scorecard(plan, network_credit=False)
missing = sorted(set(fleet.branch_id) - set(s_with.branch_id))
compare = s_without[["branch_id", "trucks_hauled_out", "score_change"]].rename(
    columns={"score_change": "score change, no credit"}).merge(
    s_with[["branch_id", "score_change"]].rename(columns={"score_change": "score change, with credit"}))
k1, k2 = st.columns([3, 2])
with k1:
    shown = s_with if network_credit else s_without
    st.markdown(f"**Scorecard {'with' if network_credit else 'without'} donor credit**")
    st.dataframe(shown.style.format(fmt), width="stretch", hide_index=True)
with k2:
    st.markdown("**With vs. without credit**")
    st.dataframe(compare.style.format({"score change, no credit": money, "score change, with credit": money,
                                       "trucks_hauled_out": "{:.0f}"}), width="stretch", hide_index=True)
    givers = compare[(compare.trucks_hauled_out > 0) | (compare["score change, with credit"] > 0)]
    givers = givers[givers["score change, no credit"] <= 0]
    if not givers.empty:
        st.caption(f"Without a credit, {', '.join(givers.branch_id)} give up trucks or returns and get "
                   f"nothing for it, so they have every reason to resist the plan.")
for b in missing:
    st.caption(f"{b}: not scored, data held for review.")

# ---------------------------------------------------------------- 5. approve
st.subheader("5. Approve")
labels = {}
for d in plan.actions:
    o = d.chosen
    bits = []
    if o.trucks_hauled:
        bits.append("haul " + ", ".join(f"{k} from {b}" for b, k, _, _ in o.haul_from))
    if o.incentive:
        bits.append(f"${o.incentive:.0f} return incentive")
    labels[f"{d.branch_id} {d.truck_class}: {' + '.join(bits)} (net {money.format(o.net)})"] = d
approved = st.multiselect("Approve actions", list(labels))
if approved:
    st.success(f"{len(approved)} action(s) approved, net {money.format(sum(labels[x].chosen.net for x in approved))}. "
               "In production this would create haul orders and price changes for review; "
               "this prototype executes nothing.")
else:
    st.write("Nothing is executed without approval.")
