"""Conservative offline baseline for passage-grounded short answers."""
import argparse
import json
import re
import sys

ABSTAIN = "ABSTAIN"
WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
STOP = set("a an the what which who how when where is are was were does do did can should of for in to and on at by be it i my many much".split())
CLAIM = re.compile(r"([^\[\]]+?)\s*((?:\[[1-9][0-9]*\]\s*)+)(?:[.;!?]\s*|$)")


def words(text):
    return WORD.findall(text.casefold())


def statements(text):
    # Decimal points between digits stay within the claim.
    return [s.strip().rstrip(".!?;") for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


def canonical(text):
    # Preserve punctuation inside the statement (units, signs, decimals).
    return " ".join(text.casefold().strip().rstrip(".!?;").split())


def relevant(query, statement):
    anchors = set(words(query)) - STOP
    return bool(anchors) and anchors <= set(words(statement))


def score(query, passages, answer):
    if not isinstance(query, str) or not query.strip() or not isinstance(answer, str):
        return 0.0
    if not isinstance(passages, list) or not 1 <= len(passages) <= 8:
        return 0.0
    if not all(isinstance(p, str) and p.strip() for p in passages):
        return 0.0
    evidence = [statements(p) for p in passages]
    answer = answer.strip()
    if answer == ABSTAIN:
        return float(not any(relevant(query, s) for group in evidence for s in group))
    if not answer or len(words(re.sub(r"\[[0-9]+\]", "", answer))) > 120:
        return 0.0
    pos = 0
    while pos < len(answer):
        match = CLAIM.match(answer, pos)
        if not match:
            return 0.0
        indices = [int(n) for n in re.findall(r"\d+", match[2]) if len(n) == 1]
        if len(indices) != match[2].count("[") or any(i > len(passages) for i in indices):
            return 0.0
        claim = canonical(match[1])
        if not relevant(query, claim) or not all(
            any(canonical(s) == claim for s in evidence[i - 1]) for i in indices
        ):
            return 0.0
        pos = match.end()
    return 1.0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Score query/passages/answer JSONL from stdin")
    parser.parse_args()
    for line in sys.stdin:
        item = json.loads(line)
        print(json.dumps({"score": score(item["query"], item["passages"], item["answer"])}))
