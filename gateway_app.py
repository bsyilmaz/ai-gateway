"""AI-Native Teams — gateway + routing for Week 10.

Two LLM tasks of different difficulty, both routed through ONE gateway function
(`call_model`), so models are chosen, logged and swapped in one place.

LiteLLM (https://docs.litellm.ai) is the gateway: one OpenAI-style call for every provider.
Model ids and keys come from the environment, never from source:

    EASY_MODEL      cheap/fast model for the easy task (sentiment)
    HARD_MODEL      stronger model for the hard task (bug explanation)
    FALLBACK_MODEL  used once if the primary model errors or times out
    <PROVIDER>_API_KEY, e.g. ANTHROPIC_API_KEY, read by LiteLLM itself

Run:
    pip install -r requirements.txt
    python gateway_app.py
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

import litellm

EASY_MODEL = os.environ.get("EASY_MODEL", "anthropic/claude-haiku-5-5")
HARD_MODEL = os.environ.get("HARD_MODEL", "anthropic/claude-sonnet-5-5")
FALLBACK_MODEL = os.environ.get("FALLBACK_MODEL", "anthropic/claude-opus-5-5")
TIMEOUT_SECONDS = float(os.environ.get("LLM_TIMEOUT_SECONDS", "60"))

# Routing rules: task name -> primary model. Unknown tasks are an error, not a silent default.
ROUTES = {"easy": EASY_MODEL, "hard": HARD_MODEL}
# Output cap per task: a one-word label needs little room; an explanation needs more.
MAX_TOKENS = {"easy": 256, "hard": 2048, "-": 1024}

# USD per 1M tokens (input, output), Anthropic list prices. Used because LiteLLM's own price
# table may not know new model ids; a model missing here falls back to LiteLLM's estimate.
PRICES = {
    "anthropic/claude-haiku-5-5": (0.10, 0.50),
    "anthropic/claude-sonnet-5-5": (2.00, 10.00),
    "anthropic/claude-opus-5-5": (4.00, 20.00),
}


@dataclass
class CallResult:
    """What the gateway records for every request, so cost and latency can be measured."""

    task: str
    model: str  # the model that actually answered
    text: str
    latency_s: float
    cost_usd: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    fell_back: bool = False
    errors: list[str] = field(default_factory=list)


def _complete(model: str, prompt: str, max_tokens: int = 1024):
    return litellm.completion(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
        timeout=TIMEOUT_SECONDS,
    )


def _cost(resp, model: str = "") -> float:
    usage = getattr(resp, "usage", None)
    if model in PRICES and usage is not None:
        price_in, price_out = PRICES[model]
        tokens_in = getattr(usage, "prompt_tokens", 0) or 0
        tokens_out = getattr(usage, "completion_tokens", 0) or 0
        return (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    try:
        return float(litellm.completion_cost(completion_response=resp) or 0.0)
    except Exception:  # noqa: BLE001  (unknown price, e.g. a local model: count as $0)
        return 0.0


def call_model(model: str, prompt: str, task: str = "-") -> CallResult:
    """Single choke point for all model calls: call, measure, and fall back at most once."""
    errors: list[str] = []
    # The primary first; the fallback only if it differs, so a failing fallback cannot loop.
    candidates = [model] + ([FALLBACK_MODEL] if FALLBACK_MODEL != model else [])
    started = time.perf_counter()
    for attempt, candidate in enumerate(candidates):
        try:
            resp = _complete(candidate, prompt, MAX_TOKENS.get(task, 1024))
        except Exception as exc:  # noqa: BLE001  (timeouts, auth, rate limits, bad model id)
            errors.append(f"{candidate}: {type(exc).__name__}: {str(exc)[:200]}")
            continue
        usage = getattr(resp, "usage", None)
        return CallResult(
            task=task,
            model=candidate,
            text=(resp["choices"][0]["message"]["content"] or "").strip(),
            latency_s=time.perf_counter() - started,
            cost_usd=_cost(resp, candidate),
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            fell_back=attempt > 0,
            errors=errors,
        )
    raise RuntimeError("all models failed: " + " | ".join(errors))


def route(task: str, prompt: str) -> CallResult:
    """Pick the model for the task, then go through the gateway."""
    if task not in ROUTES:
        raise ValueError(f"unknown task {task!r}; expected one of {sorted(ROUTES)}")
    result = call_model(ROUTES[task], prompt, task=task)
    note = " (fallback)" if result.fell_back else ""
    print(
        f"[{task}] model={result.model}{note} latency={result.latency_s:.2f}s "
        f"cost=${result.cost_usd:.6f}"
    )
    return result


# --- The two tasks -----------------------------------------------------------------
def classify_sentiment(review: str) -> str:  # EASY
    prompt = f"Reply with one word (positive/negative/neutral): {review}"
    return route("easy", prompt).text


def explain_bug(code: str) -> str:  # HARD
    return route("hard", f"Explain the bug in this code and suggest a fix:\n{code}").text


if __name__ == "__main__":
    print(classify_sentiment("This product totally changed my morning routine!"))
    print(explain_bug("def avg(xs): return sum(xs) / len(xs)  # crashes on []"))
