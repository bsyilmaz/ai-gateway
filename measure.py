"""Run 10 inputs per task through the gateway and record latency, cost and a quality check.

    python measure.py              # routed policy: easy -> EASY_MODEL, hard -> HARD_MODEL
    python measure.py --baseline   # "always strong": every request -> HARD_MODEL
    python measure.py --fallback-demo

Results go to results/<policy>.csv. Quality checks are deliberately simple and automatic:
sentiment must match the expected label; a bug explanation must mention the expected idea.
"""

from __future__ import annotations

import argparse
import csv
import re
import statistics
import time
from pathlib import Path

import gateway_app as gw

SENTIMENT = [
    ("This product totally changed my morning routine!", "positive"),
    ("Broke after two days and support never answered.", "negative"),
    ("It arrived on Tuesday.", "neutral"),
    ("Absolutely love the battery life, best purchase this year.", "positive"),
    ("The colour is fine, nothing special either way.", "neutral"),
    ("Worst headphones I have ever owned; the left side died.", "negative"),
    ("Fast shipping and the fit is perfect.", "positive"),
    ("I returned it because it smelled like burnt plastic.", "negative"),
    ("The manual is twelve pages long.", "neutral"),
    ("Not bad, but I expected more for the price.", "negative"),
]

BUGS = [
    ("def avg(xs): return sum(xs) / len(xs)", r"empty|zero|ZeroDivision"),
    ("def last(xs): return xs[len(xs)]", r"index|out of range|len\(xs\) ?- ?1|-1"),
    ("def add_item(item, items=[]):\n    items.append(item)\n    return items", r"mutable|default|shared"),
    ("for i in range(1, 10):\n    print(numbers[i])  # print all 10 numbers", r"0|zero|first|off.by.one"),
    ("if user = None:\n    login()", r"==|is None|comparison|assignment"),
    ("total = '5' + 3", r"str|type|concaten|int\("),
    ("with open('f.txt') as f:\n    data = f.read\nprint(len(data))", r"read\(\)|parenthes|call"),
    ("def is_even(n): return n % 2 == 1", r"== ?0|odd|inverted|wrong"),
    ("while i < 10:\n    print(i)", r"increment|i \+= ?1|infinite|never"),
    ("d = {'a': 1}\nprint(d['b'])", r"KeyError|\.get|missing|key"),
]


def run(policy: str) -> list[dict]:
    rows = []
    for review, expected in SENTIMENT:
        task = "hard" if policy == "baseline" else "easy"
        prompt = f"Reply with one word (positive/negative/neutral): {review}"
        rows.append(one("sentiment", task, prompt, lambda t, e=expected: e in t.lower()))
    for code, idea in BUGS:
        prompt = f"Explain the bug in this code and suggest a fix:\n{code}"
        rows.append(one("bug", "hard", prompt, lambda t, i=idea: bool(re.search(i, t, re.I))))
    return rows


def one(name: str, task: str, prompt: str, check) -> dict:
    try:
        r = gw.route(task, prompt)
    except Exception as exc:  # noqa: BLE001
        return {"task": name, "model": "-", "latency_s": "", "cost_usd": "", "tokens_in": "",
                "tokens_out": "", "ok": False, "fell_back": False, "error": str(exc)[:200]}
    time.sleep(0.5)  # stay under free-tier rate limits
    return {"task": name, "model": r.model, "latency_s": round(r.latency_s, 3),
            "cost_usd": round(r.cost_usd, 8), "tokens_in": r.prompt_tokens,
            "tokens_out": r.completion_tokens, "ok": check(r.text), "fell_back": r.fell_back,
            "error": " | ".join(r.errors)}


def summarize(rows: list[dict], policy: str) -> None:
    print(f"\n== {policy}")
    for name in ("sentiment", "bug"):
        rs = [r for r in rows if r["task"] == name and r["latency_s"] != ""]
        if not rs:
            print(f"{name}: no successful calls")
            continue
        lat = [r["latency_s"] for r in rs]
        cost = sum(r["cost_usd"] for r in rs)
        ok = sum(r["ok"] for r in rs)
        print(f"{name:9} model={rs[0]['model']:<32} median {statistics.median(lat):.2f}s "
              f"p90 {sorted(lat)[int(0.9 * (len(lat) - 1))]:.2f}s  "
              f"cost ${cost:.6f} (${cost / len(rs):.7f}/req)  quality {ok}/{len(rs)}")


def fallback_demo() -> None:
    gw.ROUTES["hard"] = "anthropic/claude-this-model-does-not-exist"
    r = gw.route("hard", "Explain the bug: def f(x): return x / 0")
    print("answered by", r.model, "| fell back:", r.fell_back, "| primary error:", r.errors[0])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", action="store_true")
    ap.add_argument("--fallback-demo", action="store_true")
    a = ap.parse_args()
    if a.fallback_demo:
        fallback_demo()
    else:
        policy = "baseline" if a.baseline else "routed"
        rows = run(policy)
        Path("results").mkdir(exist_ok=True)
        with open(f"results/{policy}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        summarize(rows, policy)
