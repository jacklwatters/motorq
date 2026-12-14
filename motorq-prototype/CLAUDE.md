# Motorq prototype: truck rebalancing decision tool

Time-boxed (3 hours) interview prototype. PLAN.md is the build plan; do one step at a time.

## Rules
- All data is SYNTHETIC; label it so in the UI and docs.
- engine.py is deterministic and unit-tested. No LLM in the decision path. Every number
  must trace to a formula and appear in a reason string.
- app.py is presentation only; no decision logic there.
- If a scenario picks the "wrong" option, tune the synthetic numbers in data.py, not the logic.
- Commit after each PLAN step. Feature freeze at 5:20: after that, only fixes, note and recording.

## Run
```bash
source .venv/bin/activate        # Python 3.9 venv
streamlit run app.py
pytest -q
```
