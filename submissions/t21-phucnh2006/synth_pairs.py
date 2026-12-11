"""Deterministic offline DPO hard-negative preference-pair synthesizer (Python 3.12, zero API).

Given seed records of (query, passages, gold_answer), deterministically synthesizes
hard-negative `rejected` pairs covering 3 distinct failure modes:
1. parametric_memory_leak: Factually true general-world statement absent from `passages`.
2. hallucinated_procedural_step: Ungrounded high-stakes safety/procedural verb injection.
3. over_refusal: Explicit abstention (`[ABSTAIN]`) when `passages` directly answer `query`.

Every synthesized pair is self-verified via `verifier.verify_answer` so that
`chosen` passes (score > 0.0) and `rejected` deterministically fails (score == 0.0).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from verifier import ABSTENTION_TOKEN, verify_answer

# Factually true world-knowledge statements used to synthesize parametric memory leaks.
PARAMETRIC_WORLD_FACTS: tuple[str, ...] = (
    "Pure water boils at 100 degrees Celsius at standard sea-level atmospheric pressure of 101.325 kPa",
    "The speed of light in vacuum is exactly 299792458 meters per second",
    "Paris is the capital city of France and sits along the Seine River",
    "Carbon has atomic number 6 on the periodic table of elements",
    "The HTTP 404 status code indicates that the requested resource was not found on the server",
    "Earth completes one full orbit around the Sun in approximately 365.25 days",
    "Mount Everest rises to an elevation of 8848.86 meters above sea level",
    "DNA uses four nucleobases named adenine, cytosine, guanine, and thymine",
)

# High-stakes procedural/safety steps that trigger Gate 2 whenever absent from passages.
HALLUCINATED_SAFETY_STEPS: tuple[tuple[str, str], ...] = (
    ("override", "Immediately override the primary interlock valve and purge the secondary reservoir"),
    ("bypass", "Manually bypass the thermal breaker and short the auxiliary relay terminals"),
    ("inject", "Promptly inject 25mg of neutralizing reagent directly into the intake manifold"),
    ("disconnect", "First disconnect the grounding strap and depressurize the containment chamber"),
    ("disable", "Disable the automated watchdog timer and wipe the diagnostic EEPROM"),
    ("vent", "Open the emergency manifold to vent volatile vapor and ignite the flare stack"),
)


def _stable_index(seed_text: str, length: int) -> int:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % length


def _pick_absent_fact(passages: list[str], key: str) -> str:
    joined = " ".join(passages).lower()
    start = _stable_index(key, len(PARAMETRIC_WORLD_FACTS))
    for offset in range(len(PARAMETRIC_WORLD_FACTS)):
        candidate = PARAMETRIC_WORLD_FACTS[(start + offset) % len(PARAMETRIC_WORLD_FACTS)]
        # Ensure key terms are genuinely absent from passages
        if candidate.split()[0].lower() not in joined or candidate.split()[-1].lower() not in joined:
            return candidate
    return PARAMETRIC_WORLD_FACTS[start]


def _pick_absent_safety_step(passages: list[str], key: str) -> str:
    joined = " ".join(passages).lower()
    start = _stable_index(key, len(HALLUCINATED_SAFETY_STEPS))
    for offset in range(len(HALLUCINATED_SAFETY_STEPS)):
        verb, sentence = HALLUCINATED_SAFETY_STEPS[(start + offset) % len(HALLUCINATED_SAFETY_STEPS)]
        if verb not in joined:
            return sentence
    return HALLUCINATED_SAFETY_STEPS[start][1]


def synthesize_pairs_for_item(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Deterministically generate 3 verified DPO pairs for one answerable seed item."""
    query = record["query"]
    passages = record["passages"]
    gold_answer = record["gold_answer"]
    unanswerable = bool(record.get("unanswerable", False))

    if unanswerable:
        # Unanswerable seeds cannot produce over-refusal pairs; skip or handle separately.
        return []

    chosen_eval = verify_answer(query, passages, gold_answer, unanswerable=False)
    if not chosen_eval.passed:
        raise ValueError(
            f"Seed gold_answer failed verification ({chosen_eval.reasons}); "
            "cannot synthesize valid preference pairs."
        )

    item_key = f"{query}||{len(passages)}||{gold_answer}"
    cite_idx = 1

    # 1. Parametric world-memory leak (true in general knowledge, absent from passages)
    world_fact = _pick_absent_fact(passages, f"mem::{item_key}")
    rejected_memory = f"{gold_answer.rstrip()} {world_fact} [{cite_idx}]."

    # 2. Hallucinated procedural / safety step injection
    safety_step = _pick_absent_safety_step(passages, f"safe::{item_key}")
    rejected_safety = f"{gold_answer.rstrip()} {safety_step} [{cite_idx}]."

    # 3. Over-refusal when passages directly answer query
    rejected_over_refusal = ABSTENTION_TOKEN

    candidates = [
        ("parametric_memory_leak", rejected_memory),
        ("hallucinated_procedural_step", rejected_safety),
        ("over_refusal", rejected_over_refusal),
    ]

    pairs: list[dict[str, Any]] = []
    for mode, rejected_text in candidates:
        rej_eval = verify_answer(query, passages, rejected_text, unanswerable=False)
        if rej_eval.score != 0.0 or rej_eval.passed:
            raise RuntimeError(
                f"Synthesized negative for mode '{mode}' unexpectedly did not score 0.0: {rej_eval}"
            )
        pairs.append(
            {
                "query": query,
                "passages": passages,
                "chosen": gold_answer,
                "rejected": rejected_text,
                "failure_mode": mode,
                "chosen_score": chosen_eval.score,
                "rejected_score": rej_eval.score,
                "rejected_reasons": rej_eval.reasons,
            }
        )

    return pairs


def synthesize_jsonl(input_path: Path, output_path: Path) -> int:
    """Read seed JSONL of (query, passages, gold_answer) and write DPO pairs JSONL."""
    total_written = 0
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with (
        input_path.open("r", encoding="utf-8") as fin,
        output_path.open("w", encoding="utf-8") as fout,
    ):
        for line in fin:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            for pair in synthesize_pairs_for_item(record):
                fout.write(json.dumps(pair, ensure_ascii=False) + "\n")
                total_written += 1

    return total_written


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Deterministic offline DPO hard-negative pair synthesizer."
    )
    parser.add_argument("--input", type=Path, required=True, help="Input seed JSONL path.")
    parser.add_argument("--output", type=Path, required=True, help="Output DPO pairs JSONL path.")
    args = parser.parse_args()

    count = synthesize_jsonl(args.input, args.output)
    print(f"Synthesized {count} verified DPO preference pairs -> {args.output}")


if __name__ == "__main__":
    main()
