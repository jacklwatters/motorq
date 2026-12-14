# [Prototype name]

Time-boxed prototype (3 hours). **All data is synthetic and illustrative.**

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
pytest -q
```

## 1. Problem interpretation
- **Stated ask:** [what the customer asked for]
- **Real problem:** [the decision they can't make well today, and what it costs]
- **Stakeholders and incentives:** [who wins, who loses, where incentives conflict]
- **Success metric:** [the one number the customer would track]

## 2. Assumptions
| Assumption | Value used | Why | How I'd validate it |
| --- | --- | --- | --- |
| [e.g. transfer cost] | [$45 + $1.60/km] | [synthetic] | [customer's logistics invoices] |

## 3. Solution
[What it does in 3 sentences. Screenshot.]
Answers three questions: what's happening, what should we do, why is that best (including when doing nothing is best).

## 4. Technical judgment
- **Engine (`engine.py`):** deterministic, unit-tested, no UI or LLM. Every recommendation traces to a formula.
- **UI (`app.py`):** presentation only; assumptions are editable so the customer can stress-test them.
- **Where AI fits / doesn't:** [e.g. no LLM in the decision path; an LLM could explain the plan in plain language or take questions, reading engine output only]

## 5. Commercial value
[Status-quo cost vs. plan value, with the assumptions above. Show sensitivity: at what assumption does the recommendation flip?]

## 6. Trade-offs and exclusions
- [What I left out and why, given 3 hours]

## 7. Path to production
1. Replace synthetic data with real feeds; data-quality checks on each input.
2. Backtest recommendations against historical outcomes before trusting them.
3. Approval workflow, audit log of who approved what.
4. Auth, CI, monitoring; measure adoption and realized value vs. forecast.
5. Reusable pieces for other customers: [list]
