# Truck Rebalancing Advisor

Time-boxed prototype (3 hours). **All data is synthetic and illustrative.**

A decision tool for a truck rental network (pickups, box trucks, moving trucks) where one-way
rentals drain some branches and pile trucks up at others. For each coming shortage it compares
**do nothing, haul, pricing, or haul + pricing** on one measure, rental-day value recovered net
of cost, and shows what the plan does to each branch's own numbers.

**Headline (chronic drain, default 15-mile redirect limit):** the plan is to **haul**, for a net
**$8,826** over 14 days, recovering **95 of 216** lost rental days. Pricing can't help yet: no
oversupplied branch is within 15 miles of the branches being drained, so no renter can be
redirected. About 120 lost days remain because the network runs out of spare trucks.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py                      # opens http://localhost:8501
pytest -q                                 # 44 tests
python engine.py                          # plain-text plan for all four scenarios
python engine.py --miles 25               # same, with a different redirect distance limit
python engine.py --sensitivity 15 25 50   # chronic drain: total net and option mix per distance
```

## 1. Problem interpretation
- **Stated ask:** trucks keep ending up in the wrong branches, costing rental days.
- **Real problem, in three layers:**
  1. **No common unit to compare the options.** HQ thinks in haul cost, revenue management in
     discounts and fees, branches in their own utilization. Nobody puts hauling, pricing and
     doing nothing side by side. The common unit here is **net value per shortage** and
     **cost per recovered rental day**.
  2. **The imbalance is predictable but handled as a surprise.** One-way flows drain the same
     branches week after week. Pricing fixes the *flow* (the cause); hauling fixes the *stock*
     (the symptom). Chronic drift is cheaper to price, *if* the oversupplied branch is close
     enough for renters to detour; acute spikes need hauling.
  3. **Branch incentives fight the network.** If giving up an idle truck shows up as a loss on
     a branch's scorecard, managers will hold on to trucks. Without a credit for donating
     branches, any central plan meets resistance.
- **Stakeholders:** HQ wants central decisions (and gets them, with approval). Revenue management
  gets pricing evaluated honestly, including leakage and how far renters will detour. Branch
  managers get a scorecard that credits them for trucks they give up.
- **Success metric:** lost rental days recovered per dollar spent (shown as net value and cost per
  recovered rental day).
- **Where connected-vehicle data helps:** GPS shows where one-way trucks are *heading* before they
  are returned, so inventory can be projected days earlier than check-in data allows.

## 2. Assumptions
| Assumption | Value used | Why | How I'd validate it |
| --- | --- | --- | --- |
| Rental-day value | pickup $70, box $110, moving $130 | synthetic, plausible daily rates | revenue per rental day by class |
| Driven haul (box, moving) | $75 + $1.20/mile per truck, arrives next day | staff time + fuel | logistics and payroll records |
| Car-hauler (pickups) | $400 + $3/mile per load of up to 5, arrives in 2 days | contract transport | carrier invoices |
| **Redirect distance** | renters only detour to a branch within **15 miles** of where they were heading | **the key unknown: decides whether pricing works at all** | pilot offers at several distances |
| Price response | 1% of one-way renters redirected per $1 of incentive, capped at 40% | unknown | an A/B pricing pilot on 1–2 lanes |
| Who can be redirected | one-way renters currently returning to oversupplied branches | they are the cause of the surplus | trip origin-destination data |
| Leakage | incentive also paid to renters who would have returned there anyway | makes pricing honestly priced | redemption data from the pilot |
| Pricing lag | takes effect on day 2 | time to publish and for renters to react | pilot |
| Demand and flows | constant daily averages (plus a 5-day spike in one scenario) | enough to show the decision logic | historical rentals by branch, class and day |
| Donor safety | a donor only gives trucks it can spare on every day of the horizon | never create a shortage to fix one | — |
| Branch credit | 50% of recovered value, paid by the receiving branch to the source | internal transfer, company total unchanged | agree with finance |

## 3. Solution
Pick a scenario and adjust the assumptions in the sidebar. The page answers, in order:
1. **What's happening:** lost and idle rental days by branch and truck class over the next 14
   days, and revenue at risk if we do nothing. In the missing-data scenario, the cost of the
   missing feed.
2. **What to do:** one row per shortage with all four options' net value side by side, the
   recommendation highlighted, and why any option is not available (e.g. "no surplus branch
   within 15 miles"). Doing nothing is a real answer when nothing pays.
3. **Why:** a reason with the numbers for every decision, and a stock-over-time chart with and
   without the plan.
4. **Who it affects:** a per-branch scorecard with utilization before and after, with and without
   a credit for donating branches.
5. **Approve:** nothing executes without a person approving it.

Results at the default assumptions (15-mile redirect limit):

| Scenario | Recommendation | Net vs. do nothing (14 days) |
| --- | --- | --- |
| Chronic drain (city branches lose 1.5–3 trucks/day) | haul on 4 shortages; "none feasible" on University box trucks (no spare trucks left, no surplus branch within 15 miles) | **$8,826** (recovers 95 of 216 lost days for $2,128) |
| Acute spike (move-out week at University District) | haul for both shortages; pricing n/a (nothing to redirect) | $3,694 (recovers all 37 lost days for $746) |
| Balanced | do nothing | $0 |
| Missing data (Lakeside's one-way feed down) | Lakeside held for review, never used as a donor | $7,845 (the missing feed costs $981) |

## 4. Technical judgment
- **Engine (`engine.py`): deterministic, mean-based, unit-tested, no UI and no LLM.** Every
  recommendation traces to a formula and comes with a reason showing the numbers. Rebalancing
  moves money and trucks; the people approving it (and the branch managers losing trucks) need
  to be able to check the arithmetic and get the same answer every time.
- **Grid search, not an optimizer.** For each shortage it tries 0..N trucks hauled × 5
  incentive levels and picks the best. Small, transparent, fast enough at this size. Shortages
  are handled in order of value at risk, and each decision uses up donor trucks and redirectable
  returns before the next is evaluated, so two shortages can't claim the same trucks.
- **Infeasible is not the same as unprofitable.** When no oversupplied branch is in range, pricing
  is shown as "n/a" with the reason, not as a small negative number. When every option is n/a,
  the shortage is labelled "none feasible" rather than "do nothing", because it needs
  directional pricing or more trucks, not a decision to wait.
- **UI (`app.py`): presentation only.** All assumptions are editable so the customer can
  stress-test them.
- **Where AI fits:** not in the decision path. Its best use is around it: drafting the
  message to each affected branch manager from the engine's output (reading numbers, never
  changing them), answering "why this and not that?" in plain language, and pulling assumptions
  out of messy inputs (carrier invoices, branch notes) for a person to confirm. Not built in the
  time box. AI tools (Claude Code) were used to build the prototype.
- **Tests (`tests/`):** 44 tests covering scenario behaviour at 15 and 50 miles, donor safety,
  the redirect distance limit, no double-counting of redirected returns, the arithmetic of every
  option, donor utilization, and the credit being an internal transfer. I checked the tests
  catch deliberately introduced bugs.

## 5. Sensitivity: redirect distance
How far renters will detour decides whether pricing is an option at all. Chronic drain, all
other assumptions at default (`python engine.py --sensitivity 15 25 50`):

| Max redirect distance | Total net | Lost days recovered (of 216) | Mix |
| --- | --- | --- | --- |
| **15 mi** (default) | **$8,826** | 95 | haul ×4, do nothing ×1 |
| 25 mi | $18,670 | 199 | haul + pricing ×4, pricing ×1 |
| 50 mi | $21,266 | 215 | pricing ×4, haul + pricing ×1 |

North Suburbs, the nearest oversupplied branch, is 16 miles from University District and 23 from
Downtown. Below 16 miles pricing has nobody to redirect. At 25 miles pricing and hauling together
more than double the net. Measuring this distance, alongside price response, is the first job
for a pricing pilot.

Hauling holds up in the acute case at any distance: it stays the answer until a driven move
costs about $600 fixed per truck (8× the assumption).

## 6. Findings
1. **The network runs out of spare trucks.** At 15 miles, about 120 lost days remain (Downtown 59,
   University 62) after every donor has given all the trucks it can spare without going short.
   That is a structural shortage: rebalancing can't fix it, and the question becomes fleet size
   or a pricing lever that actually reaches the city.
2. **The next pricing lever to model is directional one-way discounts from the suburbs into the
   city.** Today's lever only redirects renters already heading to a nearby oversupplied
   branch. A discount on one-way rentals that *start* in North Suburbs or Exurb and *end*
   Downtown or at University gets customers to drive trucks back for us, with no distance limit
   on who can be redirected.
3. **A data feed's value depends on which lever the plan relies on.** The missing Lakeside feed
   costs **$981** at 15 miles, because Lakeside can't donate trucks to the hauls. At 50 miles it
   costs **$0**, because pricing does the work and doesn't need Lakeside. Data-quality effort
   should follow the lever in use.
4. **Utilization alone rewards running short.** Giving up idle trucks costs donor branches $0 in
   projected revenue and raises their utilization (North Suburbs 39% → 45%, Exurb Retail Park
   46% → 54%, Airport Industrial 84% → 92%). Downtown looks worse, 89% → 75%, because it
   stops running out of trucks. Measure branches on rental days served, plus a credit for trucks
   they give up, and the plan works for every branch.

## 7. Trade-offs and exclusions
- **Left out:** a real demand forecast (averages are enough to show the decision logic); live
  pricing integration; routing and driver scheduling; directional one-way discounts (finding 2);
  an LLM in the decision path.
- **Known biases in the model:**
  - Hauling is only on day 0. Repeat hauls (e.g. weekly, from donors that keep filling up) are
    not modelled, so the remaining structural shortage is somewhat overstated.
  - The 14-day horizon understates pricing: a chronic drain keeps going after day 14.
  - Trucks hauled in for a spike stay where they were sent; the trip back is not costed.
  - Mean-based: no demand uncertainty, so no safety stock. Real branches would keep a buffer.
  - Distance is straight-line between branches, not drive time.
- **Missing data is flagged, not guessed:** a branch with a broken feed is excluded from planning
  and from donating until a person reviews it.

## 8. Path to production
1. Replace synthetic data with real feeds (rentals, one-way trips, connected-vehicle GPS for
   in-transit one-ways); data-quality checks on each input.
2. Run a pricing pilot to measure redirect distance, price response and leakage; replace the
   assumed values.
3. Model directional one-way discounts and compare them with adding fleet in the city branches.
4. Backtest recommendations against historical outcomes before trusting them.
5. Approval workflow, audit log, haul orders and price changes created for review.
6. Agree the branch credit with finance so the scorecard is the one managers are actually paid on.
7. Reusable pieces for other fleets: the projection, the option comparison, donor safety rules,
   and the scorecard pattern.
