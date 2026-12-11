# Week 10 Writeup: Gateway, Routing & Cost

**Gateway:** LiteLLM 1.113.2. Every model call goes through one function, `call_model()` in
[`gateway_app.py`](gateway_app.py). **Provider:** Anthropic (Claude API). **Runs:** 10 sentiment
and 10 bug-explanation inputs per configuration, three configurations, 60 measured calls in total.
These cost **$0.32**. **Implementation:** Claude Code (Claude Opus 5.5).

## 1. Routing and fallback config

| Setting | Value (env var, default in code) | Why |
| --- | --- | --- |
| `EASY_MODEL` | `anthropic/claude-haiku-5-5` ($0.10 / $0.50 per 1M tokens in/out) | One-word sentiment label |
| `HARD_MODEL` | `anthropic/claude-sonnet-5-5` ($2 / $10) | Explaining and fixing a bug |
| `FALLBACK_MODEL` | `anthropic/claude-opus-5-5` ($4 / $20) | Used once if the primary errors or times out |
| `LLM_TIMEOUT_SECONDS` | `60` | Per call; a timeout counts as a failure and triggers the fallback |
| Output cap | easy 256 tokens, hard 2048 | A label needs little room |

**Rules** (`route()` and `call_model()`):
- `easy` goes to `EASY_MODEL` and `hard` goes to `HARD_MODEL`. An unknown task raises an error
  instead of silently using a default.
- On any exception from the primary (timeout, auth, rate limit, unknown model) the gateway retries
  **once** on `FALLBACK_MODEL`.
- **Loop guard:** the candidate list is `[primary, fallback]`, and the fallback is left out when it
  is the same model as the primary. So a failing fallback raises "all models failed" and cannot
  loop.
- Every call returns the model that actually answered, the latency, the tokens, the cost and
  whether it fell back.

**Keys:** LiteLLM reads `ANTHROPIC_API_KEY` from the environment. Nothing is committed:
`.env.example` has empty values and `.env` is git-ignored.

**Proof of the fallback** ([`results/fallback-demo.txt`](results/fallback-demo.txt)): I set the
hard route to a model id that does not exist. The primary returned `NotFoundError`, and the same
request was answered by the fallback in 6.95 s, with `fell back: True` recorded. The unit tests in
[`test_gateway.py`](test_gateway.py) need no network and cover:
- each route picks its model
- a timeout falls back once
- a failing fallback stops instead of looping
- primary equal to fallback is tried only once
- an unknown task raises an error

## 2. Results (20 runs per configuration)

Latency is wall-clock time through the gateway, measured from my machine. Cost is computed from the returned token
usage at Anthropic list prices. LiteLLM's own price table did not know these new model ids, so the
gateway carries a small `PRICES` table. Output tokens include the model's adaptive thinking.

| Configuration (easy / hard) | Route | Model | Median s | Max s | Avg tokens in / out | Cost per request | Cost, 10 runs | Quality |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Routed (Haiku / Opus) | easy | claude-haiku-5-5 | 0.66 | 2.09 | 39 / 5 | $0.0000066 | $0.00007 | 10/10 |
| Routed (Haiku / Opus) | hard | claude-opus-5-5 | 6.11 | 7.76 | 44 / 670 | $0.0135688 | $0.13569 | 10/10 |
| **Baseline: always strong** | easy | claude-opus-5-5 | 0.68 | 2.88 | 39 / 21 | $0.0005728 | $0.00573 | 10/10 |
| **Baseline: always strong** | hard | claude-opus-5-5 | 5.74 | 6.80 | 44 / 617 | $0.0125088 | $0.12509 | 10/10 |
| **Recommended (Haiku / Sonnet)** | easy | claude-haiku-5-5 | 0.58 | 2.01 | 39 / 5 | $0.0000066 | $0.00007 | 10/10 |
| **Recommended (Haiku / Sonnet)** | hard | claude-sonnet-5-5 | 4.20 | 5.69 | 44 / 520 | $0.0052864 | $0.05286 | 10/10 |

Raw rows are in [`results/*.csv`](results/). There were no errors and no fallbacks during the
measured runs.

**Quality check.** It is automatic and deliberately simple:
- Sentiment must match a label I set for each input.
- A bug explanation must mention the key idea, for example "empty list / ZeroDivision" or
  "mutable default".

That shows the answer found the bug. It does not grade how good the explanation is, and 10 inputs
is a small sample.

## 3. What the numbers say, and the policy

1. **The easy route is where routing wins per request.** Haiku labels sentiment **87× cheaper**
   than Opus ($0.0000066 vs $0.00057), at the same 10/10 and the same median latency. Opus also
   wrote 4× more output tokens for a one-word answer.
2. **But my first routed setup barely saved anything overall.** With Opus on the hard route, the
   hard task is about 99% of the bill, and Opus's output length varies from run to run. In these
   runs routed Haiku/Opus ($0.136) actually cost **more** than always-Opus ($0.131). The saving on
   sentiment was smaller than the run-to-run variance on the hard task. Cutting cost means routing
   the expensive task better, not only the cheap one.
3. **Sonnet 5.5 on the hard route kept quality and cut that route by about 59%** ($0.0053 vs
   about $0.0130 per request, Opus averaged over both runs). It was also faster: median 4.2 s vs
   6.1 s.

**Recommended policy:** easy goes to Haiku 5.5, hard goes to Sonnet 5.5, and Opus 5.5 is used only
as the fallback. In production I would add an **escalation rule**: send a hard request to Opus
when Sonnet's answer fails a check (for example, the suggested fix does not pass the caller's
tests). The strong model is then paid for only when it is needed.

**Projected savings vs. "always use Opus"**, per 1,000 requests at the measured costs:

| Traffic mix | Always Opus | Haiku + Opus | **Haiku + Sonnet (recommended)** |
| --- | --- | --- | --- |
| 50% easy / 50% hard (this test) | $6.81 | $6.52 (−4%) | **$2.65 (−61%)** |
| 80% easy / 20% hard | $3.07 | $2.61 (−15%) | **$1.06 (−65%)** |
| 90% easy / 10% hard (typical: most traffic is simple) | $1.82 | $1.31 (−28%) | **$0.53 (−71%)** |

These numbers assume the 10-input quality result holds on real traffic. Before rolling this out, I
would run the same automatic checks on a larger, real sample, and watch the fallback and
escalation rate. If Sonnet escalates to Opus often, the saving shrinks.

## 4. What I learned

Putting a gateway in front of the models turned "which model?" from a code change into one line of
config. It also gave one place where every call is logged with its model, latency and cost. That
logging is what showed my first routing policy did nothing useful. Routing the cheap task looked
like the obvious win, but the bill was the hard task, and variance in Opus's output length hid the
saving completely. Treating model calls as infrastructure means the same things as for any other
dependency:
- measure the cost per route, not per app
- keep a fallback with a hard stop instead of a retry loop
- keep keys and model ids in the environment
- decide policy from data like the table above, not from model names
