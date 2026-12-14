# Truck Rebalancing Advisor

Time-boxed prototype (3 hours). **All data is synthetic and illustrative.**

A decision tool for a truck rental network (pickups, box trucks, moving trucks) where one-way
rentals drain some branches and pile trucks up at others. For each coming shortage it compares
**do nothing, haul, pricing, or haul + pricing** on one measure, rental-day value recovered net
of cost, and shows what the plan does to each branch's own numbers.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py      # opens http://localhost:8501
pytest -q                 # 24 tests
python engine.py          # plain-text plan for all four scenarios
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
     (the symptom). Chronic drift is cheaper to price; acute spikes need hauling.
  3. **Branch incentives fight the network.** If giving up an idle truck shows up as a loss on
     a branch's scorecard, managers will hold on to trucks. Without a credit for donating
     branches, any central plan meets resistance.
- **Stakeholders:** HQ wants central decisions (and gets them, with approval). Revenue management
  gets pricing evaluated honestly, including leakage. Branch managers get a scorecard that credits
  them for trucks they give up.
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
| Price response | 1% of one-way renters redirected per $1 of incentive, capped at 40% | **the key unknown** | an A/B pricing pilot on 1–2 lanes |
| Who can be redirected | one-way renters currently returning to oversupplied branches | they are the cause of the surplus | trip origin-destination data |
| Leakage | incentive also paid to renters who would have returned there anyway | makes pricing honestly priced | redemption data from the pilot |
| Pricing lag | takes effect on day 2 | time to publish and for renters to react | pilot |
| Demand and flows | constant daily averages (plus a 5-day spike in one scenario) | enough to show the decision logic | historical rentals by branch, class and day |
| Donor safety | a donor only gives trucks it can spare on every day of the horizon | never create a shortage to fix one | — |
| Branch credit | 50% of recovered value, paid by the receiving branch to the source | internal transfer, company total unchanged | agree with finance |

## 3. Solution
Pick a scenario and adjust the assumptions in the sidebar. The page answers, in order:
1. **What's happening:** lost and idle rental days by branch and truck class over the next 14
   days, and revenue at risk if we do nothing.
2. **What to do:** one row per shortage with all four options' net value side by side and the
   recommendation highlighted. Doing nothing is a real answer when nothing pays.
3. **Why:** a reason with the numbers for every decision, and a stock-over-time chart with and
   without the plan.
4. **Who it affects:** a per-branch scorecard, with and without a credit for donating branches.
5. **Approve:** nothing executes without a person approving it.

| Scenario | Recommendation | Net vs. do nothing (14 days) |
| --- | --- | --- |
| Chronic drain (city branches lose 1.5–3 trucks/day) | pricing on 4 shortages, haul + pricing on 1 | $21,266 (recovers 215 of 216 lost days for $3,003) |
| Acute spike (move-out week at University District) | haul for both shortages; pricing is negative (nothing to redirect) | $3,694 (recovers 37 lost days for $746) |
| Balanced | do nothing | $0 |
| Missing data (Lakeside's one-way feed down) | Lakeside held for review, never used as a donor | $21,266 |

## 4. Technical judgment
- **Engine (`engine.py`): deterministic, mean-based, unit-tested, no UI and no LLM.** Every
  recommendation traces to a formula and comes with a reason showing the numbers. Rebalancing
  moves money and trucks; the people approving it (and the branch managers losing trucks) need
  to be able to check the arithmetic and get the same answer every time.
- **Grid search, not an optimizer.** For each shortage it tries 0..N trucks hauled × 5
  incentive levels and picks the best. Small, transparent, fast enough at this size. Shortages
  are handled in order of value at risk, and each decision uses up donor trucks and redirectable
  returns before the next is evaluated, so two shortages can't claim the same trucks.
- **UI (`app.py`): presentation only.** All assumptions are editable so the customer can
  stress-test them.
- **Where AI fits:** not in the decision path. Its best use is around it: drafting the
  message to each affected branch manager from the engine's output (reading numbers, never
  changing them), answering "why this and not that?" in plain language, and pulling assumptions
  out of messy inputs (carrier invoices, branch notes) for a person to confirm. Not built in the
  time box. AI tools (Claude Code) were used to build the prototype.
- **Tests (`tests/`):** 24 tests covering scenario behaviour, donor safety, no double-counting of
  redirected returns, the arithmetic of every option, and the credit being an internal
  transfer. I checked the tests catch deliberately introduced bugs.

## 5. Commercial value and sensitivity
- **Chronic drain:** $24.3k of rental-day revenue at risk over 14 days; the plan recovers
  nearly all of it for about $3k: **$21.3k net**, about $13–20 per recovered rental day.
- **Price response is the assumption that matters most:**

  | Redirected per $1 of incentive | Net | Mix |
  | --- | --- | --- |
  | 0% (pricing does nothing) | $8.8k | haul only; University box trucks get nothing, because nearby donors are used up |
  | 0.2% | $12.7k | mostly haul + pricing |
  | 0.6% | $20.3k | haul + pricing everywhere |
  | 1.0% (default) | $21.3k | mostly pricing |

  Even a weak response is worth $4k over hauling alone, so **a pricing pilot is the first thing
  I'd run.**
- **Hauling holds up in the acute case:** it stays the answer until a driven move costs about
  $600 fixed per truck (8× the assumption).

## 6. Trade-offs and exclusions
- **Left out:** a real demand forecast (averages are enough to show the decision logic); live
  pricing integration; routing and driver scheduling; an LLM in the decision path.
- **Known biases in the model:**
  - Hauling is only on day 0. Repeat hauls (e.g. weekly, from donors that keep filling up) are
    not modelled, which slightly favours pricing in a chronic drain.
  - The 14-day horizon works the other way: a chronic drain keeps going after day 14, so pricing's
    value is understated.
  - Trucks hauled in for a spike stay where they were sent; the trip back is not costed.
  - Mean-based: no demand uncertainty, so no safety stock. Real branches would keep a buffer.
- **Missing data is flagged, not guessed:** a branch with a broken feed is excluded from planning
  and from donating until a person reviews it.

## 7. Path to production
1. Replace synthetic data with real feeds (rentals, one-way trips, connected-vehicle GPS for
   in-transit one-ways); data-quality checks on each input.
2. Run a pricing pilot to measure price response and leakage; replace the assumed values.
3. Backtest recommendations against historical outcomes before trusting them.
4. Approval workflow, audit log, haul orders and price changes created for review.
5. Agree the branch credit with finance so the scorecard is the one managers are actually paid on.
6. Reusable pieces for other fleets: the projection, the option comparison, donor safety rules,
   and the scorecard pattern.
