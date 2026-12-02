"""Deterministic Hard-Negative DPO Pair Synthesizer (t=21).

Given seed records (query, passages, gold_answer), deterministically synthesizes
hard-negative `rejected` pairs covering 3 distinct failure modes:
1. parametric_world_memory_leak
2. hallucinated_procedural_safety_step
3. over_refusal
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from verifier import ABSTENTION_TOKEN, verify_answer


def synthesize_dpo_pairs(seed_records: Iterable[dict]) -> list[dict]:
    """Deterministically generate verified (chosen, rejected) DPO preference pairs."""
    pairs: list[dict] = []
    for idx, rec in enumerate(seed_records):
        query = rec["query"]
        passages = list(rec["passages"])
        gold = rec["gold_answer"]
        gold_report = verify_answer(query, passages, gold, expect_abstain=False)
        if not gold_report.passed:
            continue

        # Failure Mode 1: Parametric world-memory leak (true general fact absent from passages)
        leak_rejected = (
            f"{gold} Additionally, the Eiffel Tower in Paris stands 330 meters tall "
            f"and water boils at 100 degrees Celsius at standard sea-level pressure [1]."
        )
        # Failure Mode 2: Hallucinated procedural / safety step injection
        safety_rejected = (
            f"{gold} Immediately bypass the interlock, inject epinephrine, and purge the manifold [1]."
        )
        # Failure Mode 3: Over-refusal when passages directly answer query
        refusal_rejected = f"{ABSTENTION_TOKEN}: The provided passages do not contain enough information."

        candidates = [
            ("parametric_world_memory_leak", leak_rejected),
            ("hallucinated_procedural_safety_step", safety_rejected),
            ("over_refusal", refusal_rejected),
        ]
        for mode, rej in candidates:
            rej_report = verify_answer(query, passages, rej, expect_abstain=False)
            if rej_report.score == 0.0:
                pairs.append({
                    "pair_id": f"dpo-{idx:04d}-{mode}",
                    "failure_mode": mode,
                    "query": query,
                    "passages": passages,
                    "chosen": gold,
                    "chosen_score": gold_report.score,
                    "rejected": rej,
                    "rejected_score": rej_report.score,
                    "rejected_reasons": list(rej_report.reasons),
                })
    return pairs


def process_jsonl(input_path: str | Path, output_path: str | Path) -> int:
    seeds = [json.loads(line) for line in Path(input_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    pairs = synthesize_dpo_pairs(seeds)
    out = "\n".join(json.dumps(p, sort_keys=True) for p in pairs) + ("\n" if pairs else "")
    Path(output_path).write_text(out, encoding="utf-8")
    return len(pairs)
