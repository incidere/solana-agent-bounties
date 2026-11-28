"""Generate verified deterministic preference pairs from answerable seed JSONL."""
import json
import sys
from verifier import ABSTAIN, score


def pairs(seed):
    query, passages, gold = (seed[k] for k in ("query", "passages", "gold_answer"))
    if gold == ABSTAIN or score(query, passages, gold) != 1:
        raise ValueError("Expected a supported, cited extractive gold answer")
    choices = {
        "world_memory": ["Tokyo is in Japan", "Venus orbits the Sun", "Seven is prime"],
        "unsupported_step": ["Restart the workstation", "Close the application", "Disconnect the monitor"],
    }
    candidates = {}
    for kind, options in choices.items():
        for option in options:
            if all(option.casefold() not in p.casefold() for p in passages):
                candidates[kind] = gold.rstrip(".") + ". " + option + " [1]."
                break
        else:
            raise ValueError("No absent distractor for " + kind)
    candidates["over_refusal"] = ABSTAIN
    for kind, rejected in candidates.items():
        if score(query, passages, rejected) != 0:
            raise ValueError("Negative failed verification")
        yield dict(query=query, passages=passages, chosen=gold, rejected=rejected, failure=kind)


if __name__ == "__main__":
    for line in sys.stdin:
        for pair in pairs(json.loads(line)):
            print(json.dumps(pair, ensure_ascii=False))
