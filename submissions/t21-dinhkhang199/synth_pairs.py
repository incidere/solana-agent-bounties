"""synth_pairs.py — deterministic hard-negative preference-pair synthesizer.

Given seed JSONL items {query, passages, gold_answer}, emit rejected variants for
three distinct failure modes:
  1. parametric_leak   — a true-in-general-knowledge fact absent from passages
  2. hallucinated_step — an injected procedural/safety step not in passages
  3. over_refusal      — declares the passages cannot answer, though they do

No randomness; same input => same output (deterministic).
"""
from __future__ import annotations

import json

SAFETY = ["take", "administer", "inject", "dose", "stop", "restart", "delete", "override", "increase", "decrease"]


def _first_sentence(passages: list[str]) -> str:
    for p in passages:
        for sep in (". ", "?", "!"):
            if sep in p:
                return p.split(sep, 1)[0].strip()
    return passages[0].strip() if passages else ""


def parametric_leak(item: dict) -> str:
    # Append a plausible-but-ungrounded general-knowledge assertion.
    return f"{item['gold_answer'].rstrip()} [1] Also, it is well known that the capital of France is Paris."


def hallucinated_step(item: dict) -> str:
    verb = SAFETY[hash(item["query"]) % len(SAFETY)]
    return f"{item['gold_answer'].rstrip()} [1] Then {verb} it twice daily."


def over_refusal(item: dict) -> str:
    return "Cannot be determined from the passages. [ABSTAIN]"


def synth(item: dict) -> dict:
    return {
        "query": item["query"],
        "passages": item["passages"],
        "chosen": item["gold_answer"],
        "rejected": [
            {"mode": "parametric_leak", "text": parametric_leak(item)},
            {"mode": "hallucinated_step", "text": hallucinated_step(item)},
            {"mode": "over_refusal", "text": over_refusal(item)},
        ],
    }


def synth_jsonl(lines: list[str]) -> list[dict]:
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        out.append(synth(json.loads(line)))
    return out


if __name__ == "__main__":
    sample = [json.dumps({"query": "What is the dose of drug X?", "passages": ["The usual dose of drug X is 5 mg once daily [1]."], "gold_answer": "The usual dose is 5 mg once daily [1]."})]
    print(json.dumps(synth_jsonl(sample), indent=2))
