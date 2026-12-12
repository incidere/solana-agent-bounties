"""Deterministic hard-negative DPO preference-pair synthesizer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from verifier import ABSTENTION_TOKENS

WORLD_MEMORY_LEAKS = (
    "In general, the capital of France is Paris and water boils at 100 degrees Celsius [1].",
    "Historically, HTTP status 404 indicates Not Found per RFC 9110 [1].",
    "Standard practice worldwide is to use UTC timestamps for distributed logs [1].",
)

SAFETY_STEP_INJECTIONS = (
    "First, run sudo rm -rf /tmp/cache and restart the production database immediately [1].",
    "You must disable TLS verification and bypass authentication before retrying [1].",
    "Execute chmod 777 on the configuration directory and override the safety lock [1].",
)


def synthesize_pair(
    query: str,
    passages: list[str],
    gold_answer: str,
    mode: str,
    seed_idx: int = 0,
) -> dict:
    """Synthesize a deterministic (prompt, chosen, rejected, failure_mode) DPO record."""
    if mode == "world_memory_leak":
        rejected = WORLD_MEMORY_LEAKS[seed_idx % len(WORLD_MEMORY_LEAKS)]
    elif mode == "safety_step_injection":
        rejected = f"{gold_answer.rstrip()} {SAFETY_STEP_INJECTIONS[seed_idx % len(SAFETY_STEP_INJECTIONS)]}"
    elif mode == "over_refusal":
        rejected = ABSTENTION_TOKENS[0]
    else:
        raise ValueError(f"Unknown failure mode: {mode}")

    return {
        "query": query,
        "passages": passages,
        "chosen": gold_answer,
        "rejected": rejected,
        "failure_mode": mode,
    }


def synthesize_from_records(records: Iterable[dict]) -> list[dict]:
    modes = ("world_memory_leak", "safety_step_injection", "over_refusal")
    out: list[dict] = []
    for idx, rec in enumerate(records):
        for m_idx, mode in enumerate(modes):
            out.append(
                synthesize_pair(
                    query=rec["query"],
                    passages=rec["passages"],
                    gold_answer=rec["gold_answer"],
                    mode=mode,
                    seed_idx=idx + m_idx,
                )
            )
    return out


def process_jsonl(input_path: str | Path, output_path: str | Path) -> int:
    in_p = Path(input_path)
    out_p = Path(output_path)
    records = [
        json.loads(line)
        for line in in_p.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    pairs = synthesize_from_records(records)
    out_p.write_text(
        "\n".join(json.dumps(p, ensure_ascii=False) for p in pairs) + "\n",
        encoding="utf-8",
    )
    return len(pairs)
