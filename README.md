# LLM Gateway & Routing (Week 10)

Two LLM tasks (easy: sentiment, hard: bug explanation) routed through one `call_model` choke
point via **LiteLLM**, with task-aware routing, a single fallback, and cost/latency measurement.

## Setup
```bash
pip install -r requirements.txt
# keys come from the environment, never from source:
export ANTHROPIC_API_KEY=...        # see .env.example for the model variables
python gateway_app.py               # one request per task
pytest                              # routing/fallback tests, no network
python measure.py                   # 10 inputs per task -> results/routed.csv
python measure.py --baseline        # everything on HARD_MODEL -> results/baseline.csv
python measure.py --fallback-demo   # primary = a model that does not exist
```

## Policy (defaults)
| Route | Model |
| --- | --- |
| easy | `anthropic/claude-haiku-5-5` |
| hard | `anthropic/claude-sonnet-5-5` |
| fallback (once, on error/timeout) | `anthropic/claude-opus-5-5` |

Override any of them with `EASY_MODEL`, `HARD_MODEL`, `FALLBACK_MODEL`. Results and the reasoning
behind the policy are in [`writeup.md`](writeup.md).

## Files
- `gateway_app.py` — routing, fallback, cost and latency per call
- `measure.py` — the 20-run measurement and the fallback demo
- `test_gateway.py` — routing and fallback tests (fakes, no network)
- `results/` — raw CSVs and summaries from the measured runs
