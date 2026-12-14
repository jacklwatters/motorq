# PLAN: Truck rebalancing decision tool (3-hour prototype)
Reuse the starter structure (data.py / engine.py / app.py / tests). Replace the
branch-move logic. All figures synthetic; units USD and miles. Deterministic, mean-based
projections (no probability model): explainable line by line.

## Step 1. data.py
- 6 branches with x,y miles; 3 truck classes: pickup, box, moving.
- Per branch x class: on_hand, daily_demand (rentals/day), net_one_way_flow
  (trucks/day, + arriving / - leaving), one_way_volume_out (trucks/day leaving on one-way).
- Rental-day value: pickup $70, box $110, moving $130.
- Haul costs: box/moving driven = $75 + $1.20/mile, 1 truck, arrives next day;
  pickups by car-hauler = $400 + $3/mile per load, up to 5 trucks, arrives in 2 days.
- Scenarios: "chronic_drain" (2 branches lose 1-3 trucks/day), "acute_spike"
  (one branch demand jumps for 5 days), "balanced", "missing_data" (one branch flow is NaN).
- Seeded, reproducible.
- [AMENDED] Acute spike needs demand that varies by day: add spike_extra, spike_start,
  spike_days columns; engine builds the daily demand series from them.
- [AMENDED] Net flows for each class sum to ~0 across the network (trucks are conserved:
  what drains from one branch piles up at another).

## Step 2. engine.py
- project(stock, demand, flow, horizon=14): daily stock path; lost_days = sum max(0, demand - stock);
  idle_days = sum max(0, stock - demand).
- For each branch x class with lost_days > 0, evaluate a small grid and pick max net value:
    haul k trucks (k = 0..shortfall) from the nearest donor with idle_days over the whole
    horizon (never create a shortage at the donor),
    x return incentive $ in {0, 10, 20, 30, 40} per one-way rental returned to this branch.
  Pricing response (ASSUMPTION, slider): redirect_rate = min(0.4, elasticity * incentive),
    elasticity default 0.01 per $. Redirected trucks/day = redirect_rate * one_way_volume
    on lanes into this branch; effect starts day 2.
  Incentive cost = incentive * redirected * days  +  leakage: incentive paid to renters who
    would have returned there anyway (base inflow * incentive * days).
  net = (lost_days_recovered * value) - haul_cost - incentive_cost - (donor lost_days_added * value)
  "Do nothing" = net 0 baseline. Return option name, net, cost per recovered rental day,
  and a reason string with the numbers.
- Missing or invalid inputs: exclude that branch x class and flag for human review.
- branch_scorecard(plan, network_credit: bool): per-branch rental days and revenue before/after;
  with network_credit, a donor branch is credited the rental-day value its trucks earn elsewhere.
- [AMENDED] "Lanes into this branch" is undefined: the data has no origin-destination lanes.
  Redirect pool = one-way returns of that class currently landing at SURPLUS branches
  (net flow > 0, excluding the target). This is revenue management's lever exactly:
  a discount at the short branch / higher drop fee at the oversupplied one.
- [AMENDED] Base inflow for leakage = one_way_volume_out + net_one_way_flow (gross one-way
  returns into the branch); invalid if negative.
- [AMENDED] shortfall = the largest single-day gap (demand - stock) over the horizon.
- [AMENDED] Imbalances compete for the same donor trucks and redirect pool. Process them in
  order of $ at risk and deduct allocated donor trucks / pool before evaluating the next.
- [NOTE] A 14-day horizon understates pricing: a chronic drain continues after day 14,
  so hauling has to be repeated while pricing keeps working. State this in the note.

## Step 3. tests
Chronic drain prefers pricing or hybrid; acute spike prefers haul; balanced does nothing;
very high haul cost and zero elasticity does nothing; donor never goes short;
missing data excluded; net = recovered value minus all costs (arithmetic check).

## Step 4. app.py (Streamlit)
Sidebar: scenario, horizon, rental-day values, haul costs, elasticity, max incentive, network credit toggle.
Sections: 1) What's happening: lost and idle rental days by branch x class (heatmap) and total $ at risk.
2) What to do: one row per imbalance: recommended option, net vs. do nothing, cost per recovered
day, with the 4 options side by side. 3) Why: reason strings. 4) Who it affects: branch scorecard,
with and without network credit. 5) Approve: multiselect, nothing executes without approval.
Label all data SYNTHETIC.

## Step 5. [OPTIONAL, only if before the 5:20 feature freeze] AI explanation
Brief asks where AI vs deterministic logic is used. LLM drafts a plain-language message to each
affected branch manager from engine output only (reads numbers, never changes them);
template fallback when no API key. Otherwise cover this in the note only.
