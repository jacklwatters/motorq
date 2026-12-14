"""Streamlit UI. Presentation only: every decision and number comes from engine.py.

Run:  streamlit run app.py
"""
import copy

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from data import CLASSES, COMPLETE_DATA_VERSION, HAUL, RENTAL_DAY_VALUE, SCENARIOS, make_fleet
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
    max_redirect_miles = st.slider("Max redirect distance (miles)", 0, 50, 15, 1,
                                   help="ASSUMPTION. Only one-way renters headed to an oversupplied branch "
                                        "within this distance of the short branch can be redirected.")

    st.header("Branch incentives")
    network_credit = st.toggle("Credit donating branches", value=True,
                               help="Branches whose trucks are hauled or redirected away are credited "
                                    "a share of the value those trucks earn elsewhere.")
    credit_share = st.slider("Share of recovered value credited (%)", 0, 100, 50, 5) / 100

a = Assumptions(horizon_days=horizon, elasticity_per_dollar=elasticity, max_redirect_rate=max_redirect,
                max_incentive=max_incentive, max_redirect_miles=max_redirect_miles, rental_day_value=values, haul=haul, credit_share=credit_share)
fleet = make_fleet(scenario)
plan = plan_rebalancing(fleet, a)
rows = plan.rows
opts = options_table(plan)
money = "${:,.0f}"


def md(text: str) -> str:
    """Escape $ so Streamlit markdown doesn't render text between two dollar amounts as LaTeX math."""
    return text.replace("$", "\\$")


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
if scenario in COMPLETE_DATA_VERSION:
    full = plan_rebalancing(make_fleet(COMPLETE_DATA_VERSION[scenario]), a)
    gap = full.total_net - plan.total_net
    m1, m2, m3 = st.columns(3)
    m1.metric("Net with full data", money.format(full.total_net))
    m2.metric("Net with the feed missing", money.format(plan.total_net))
    m3.metric("Cost of the missing feed", money.format(gap))
    st.caption("Same network and assumptions, with and without the broken feed. The branch can't be "
               "planned or used as a donor until someone reviews it, so the plan loses its trucks. "
               "This is what fixing the feed is worth over the planning horizon.")

# ---------------------------------------------------------------- 2. what to do
st.subheader("2. What to do")
if plan.actions:
    st.success(md(f"{len(plan.actions)} action(s). Expected net value **{money.format(plan.total_net)}** over "
                  f"{horizon} days vs. doing nothing, recovering "
                  f"{(rows.lost_before - rows.lost_after).sum():,.0f} of {rows.lost_before.sum():,.0f} "
                  f"lost rental days."))
elif plan.decisions:
    st.info("Recommendation: **do nothing**. Shortages exist, but no option recovers more than it costs "
            "under these assumptions.")
else:
    st.info("Recommendation: **do nothing**. No branch is heading for a shortage.")

if not opts.empty:
    options = {"do nothing": None, "haul": f"net_{HAUL_ONLY}", "pricing": f"net_{PRICING}",
               "haul + pricing": f"net_{HYBRID}"}
    def _cells(values) -> list:
        """Money as text, 'n/a' where the option isn't feasible (Streamlit shows nulls as 'None')."""
        nums = pd.to_numeric(pd.Series(values), errors="coerce")
        return ["n/a" if pd.isna(v) else money.format(v) for v in nums]

    show = pd.DataFrame({
        "shortage": opts.branch + " " + opts.truck_class,
        "at risk": _cells(opts.value_at_risk),
        "recommended": opts.recommended,
        "cost / recovered day": _cells(opts.cost_per_recovered_day),
        **{name: (_cells([0] * len(opts)) if col is None else _cells(opts[col]))
           for name, col in options.items()},
        "why n/a": opts.not_available,
    })

    def _highlight(r):
        pick = "do nothing" if r.recommended == "none feasible" else r.recommended  # what happens
        return ["background-color: rgba(46,160,67,0.25)" if c == pick else "" for c in r.index]

    money_cols = ["at risk", "cost / recovered day", *options]
    st.dataframe(show.style.apply(_highlight, axis=1).set_properties(subset=money_cols,
                                                                    **{"text-align": "right"}),
                 width="stretch", hide_index=True,
                 column_config={"why n/a": st.column_config.TextColumn(width="large")})
    st.caption("Net value of each option vs. doing nothing; the recommended one is highlighted. "
               "'n/a' means the option is not feasible and 'why n/a' says why "
               "(haul + pricing is n/a whenever either part is).")

# ---------------------------------------------------------------- 3. why
st.subheader("3. Why")
for d in plan.decisions:
    st.markdown(md(f"**{d.branch_id} {d.truck_class}** ({d.lost_days:.1f} lost days, "
                   f"{money.format(d.value_at_risk)} at risk): {d.reason()}"))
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
s_with = branch_scorecard(plan, network_credit=True)
s_without = branch_scorecard(plan, network_credit=False)
missing = sorted(set(fleet.branch_id) - set(s_with.branch_id))
card = pd.DataFrame({
    "Branch": s_without.branch_id,
    "Trucks out": s_without.trucks_hauled_out,
    "Trucks in": s_without.trucks_hauled_in,
    "Util. before": s_without.utilization_before,
    "Util. after": s_without.utilization_after,
    "Revenue change": s_without.revenue_after - s_without.revenue_before,
    "Incentive cost": s_without.incentive_cost,
    "Score, no credit": s_without.score_change,
    "Score, with credit": s_with.score_change,
})


def _utilization_caption(card: pd.DataFrame, plan, names: dict) -> str:
    """Section 4 caption, built from the live scorecard so it stays true for any scenario."""
    if not plan.actions:
        return "No trucks move and no prices change, so no branch's numbers change."
    pct = "{:.0%}".format
    def change(r):
        return f"{names[r.Branch]} {pct(r['Util. before'])} \u2192 {pct(r['Util. after'])}"
    donors = {b for d in plan.actions for b, *_ in d.chosen.haul_from}
    donors |= {b for d in plan.actions for b in d.chosen.redirected_from}
    donors -= {d.branch_id for d in plan.actions}
    dc = card[card.Branch.isin(donors)].assign(gain=lambda x: x["Util. after"] - x["Util. before"])
    dc = dc[dc.gain > 0.005].nlargest(2, "gain").sort_index()   # biggest two, in branch order
    rc = card[card.Branch.isin({d.branch_id for d in plan.actions})].assign(
        drop=lambda x: x["Util. before"] - x["Util. after"])
    rc = rc[rc["drop"] > 0.005].nlargest(1, "drop")
    parts = []
    if not dc.empty:
        lost = card[card.Branch.isin(donors)]["Revenue change"].clip(upper=0).abs().sum()
        parts.append(f"Giving up idle trucks costs donor branches ${lost:,.0f} in projected revenue and raises "
                     f"their utilization ({', '.join(change(r) for _, r in dc.iterrows())}).")
    if not rc.empty:
        r = rc.iloc[0]
        parts.append(f"The branch that looks worse on utilization is the one being fixed: {names[r.Branch]} "
                     f"drops {pct(r['Util. before'])} \u2192 {pct(r['Util. after'])} because it stops running "
                     f"out of trucks. Utilization alone rewards running short.")
    parts.append("Measure branches on rental days served, plus a credit for trucks they give up, "
                 "and the plan works for every branch.")
    return " ".join(parts)


st.caption(md(_utilization_caption(card, plan, dict(zip(fleet.branch_id, fleet.name)))))
active = "Score, with credit" if network_credit else "Score, no credit"
st.dataframe(
    card.style.format({"Trucks out": "{:.0f}", "Trucks in": "{:.0f}", "Util. before": "{:.0%}",
                       "Util. after": "{:.0%}", "Revenue change": money, "Incentive cost": money,
                       "Score, no credit": money, "Score, with credit": money}, na_rep="n/a")
    .apply(lambda c: ["font-weight: bold; background-color: rgba(46,160,67,0.15)"] * len(c), subset=[active]),
    width="stretch", hide_index=True)
givers = card[((card["Trucks out"] > 0) | (card["Score, with credit"] > card["Score, no credit"]))
              & (card["Score, no credit"] <= 0)]
if not givers.empty:
    st.caption(f"Without a credit, {', '.join(givers.Branch)} give up trucks or returns and get nothing for "
               f"it, so they have every reason to resist the plan. Highlighted column follows the sidebar toggle.")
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
    st.success(md(f"{len(approved)} action(s) approved, net "
                  f"{money.format(sum(labels[x].chosen.net for x in approved))}. "
                  "In production this would create haul orders and price changes for review; "
                  "this prototype executes nothing."))
else:
    st.write("Nothing is executed without approval.")
