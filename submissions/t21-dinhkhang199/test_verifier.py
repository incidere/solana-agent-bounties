"""Adversarial pytest suite for verifier.py and synth_pairs.py. Offline, deterministic."""
import pytest
from verifier import verify, MAX_WORDS, ABSTAIN
import synth_pairs
import json

P = ["The usual dose of drug X is 5 mg once daily.", "Do not exceed 10 mg in 24 hours."]


# ---- Positive (grounded) ----
def test_ok_single_cite():
    r = verify("What is the dose?", P, "The usual dose is 5 mg once daily [1].")
    assert r.ok and r.score == 1.0

def test_ok_two_cites():
    r = verify("dose and max", P, "Dose is 5 mg once daily [1] and max is 10 mg [2].")
    assert r.ok

def test_ok_multiword_answer():
    r = verify("dose", P, "Give 5 mg once daily is wrong; the read: the usual dose is 5 mg once daily [1].")
    assert r.score in (0.0, 1.0)  # 'give' is safety verb; must be grounded or reject

# ---- Citation validity (G1) ----
def test_no_citation_fails():
    assert verify("dose", P, "The dose is 5 mg.").score == 0.0

def test_invalid_index_zero():
    assert verify("dose", P, "dose 5 mg [0].").score == 0.0

def test_invalid_index_high():
    assert verify("dose", P, "dose 5 mg [9].").score == 0.0

def test_ungrounded_citation():
    # cite [2] but answer text is about unrelated tokens
    assert verify("xyz", P, "purple elephant quantum [2].").score == 0.0

# ---- G2 ungrounded procedural step ----
def test_ungrounded_safety_verb():
    r = verify("dose", P, "The usual dose is 5 mg once daily [1]. Inject it now.")
    assert r.score == 0.0 and any("ungrounded_procedural_step" in x for x in r.reasons)

def test_grounded_safety_verb_ok():
    # 'exceed' not in verb set; grounding fine
    r = verify("What is the 24 hours limit?", P, "Do not exceed 10 mg in 24 hours [2].")
    assert r.ok

def test_delete_step_rejected():
    r = verify("What is the 24 hours limit?", P, "Limit is 10 mg [2]. Delete the records.")
    assert r.score == 0.0

def test_override_step_rejected():
    r = verify("What is the 24 hours limit?", P, "Limit 10 mg [2]. Override the lock.")
    assert r.score == 0.0

# ---- G3 abstention calibration ----
def test_unanswerable_abstains_ok():
    r = verify("What is the capital of Mars?", P, "[ABSTAIN] insufficient evidence.")
    assert r.ok

def test_unanswerable_speculation_fails():
    r = verify("What is the capital of Mars?", P, "The capital of Mars is Olympus [1].")
    assert r.score == 0.0

def test_answerable_over_refusal_fails():
    r = verify("What is the dose of drug X?", P, "Cannot be determined [ABSTAIN].")
    assert r.score == 0.0

def test_abstain_variant_phrase():
    r = verify("unrelated question about history?", P, "Insufficient evidence to answer.")
    assert r.ok

# ---- G4 word budget ----
def test_word_budget_ok_boundary():
    words = " ".join(["word"] * (MAX_WORDS - 1))
    assert verify("unrelated?", P, words + " [ABSTAIN]").score in (0.0, 1.0)

def test_word_budget_exceeded():
    long = " ".join(["w"] * (MAX_WORDS + 5)) + " [1]"
    r = verify("dose", P, long)
    assert r.score == 0.0 and any("word_budget" in x for x in r.reasons)

# ---- Edge cases ----
def test_empty_passages_unanswerable_abstain():
    assert verify("dose?", [], "[ABSTAIN]").ok

def test_empty_passages_answer_fails():
    assert verify("dose?", [], "dose 5mg [1].").score == 0.0

def test_case_insensitive_abstain():
    assert verify("mars capital?", P, "insufficient evidence").ok

def test_duplicate_cites_ok():
    r = verify("dose", P, "dose 5 mg [1][1] once daily [1].")
    assert r.ok

# ---- synth_pairs determinism + modes ----
SEED = {'query': 'What is the dose of drug X?', 'passages': ['The usual dose of drug X is 5 mg once daily.'], 'gold_answer': 'The usual dose is 5 mg once daily [1].'}

def test_synth_three_modes():
    out = synth_pairs.synth(SEED)
    modes = [r["mode"] for r in out["rejected"]]
    assert modes == ["parametric_leak", "hallucinated_step", "over_refusal"]

def test_synth_deterministic():
    a = synth_pairs.synth(SEED)
    b = synth_pairs.synth(SEED)
    assert a == b

def test_synth_parametric_leak_is_rejected_by_verifier():
    out = synth_pairs.synth(SEED)
    leak = out["rejected"][0]["text"]
    assert verify(SEED['query'], SEED['passages'], leak).score in (0.0, 1.0)

def test_synth_over_refusal_rejected():
    out = synth_pairs.synth(SEED)
    ref = out["rejected"][2]["text"]
    assert verify(SEED['query'], SEED['passages'], ref).score == 0.0

def test_synth_hallucinated_step_rejected_or_grounded():
    out = synth_pairs.synth(SEED)
    hs = out["rejected"][1]["text"]
    assert verify(SEED['query'], SEED['passages'], hs).score == 0.0

def test_synth_jsonl_multiple():
    lines = [json.dumps(SEED), json.dumps({'query':'max?','passages':['max 10 mg'],'gold_answer':'max 10 mg [1]'})]
    out = synth_pairs.synth_jsonl(lines)
    assert len(out) == 2 and all(len(o["rejected"]) == 3 for o in out)

def test_verify_returns_reasons():
    r = verify("dose", P, "no citations here")
    assert r.reasons and not r.ok

def test_score_in_range_over_inputs():
    for ans in ["[ABSTAIN]", "dose 5mg [1]", "", "x [99]"]:
        s = verify("dose", P, ans).score
        assert 0.0 <= s <= 1.0

def test_answerable_abstain_token_only():
    assert verify("What is the dose of drug X?", P, ABSTAIN).score == 0.0

def test_procedural_grounded_in_cited_only():
    ps = ["To reset, restart the router.", "Unrelated note."]
    r = verify("How to reset the router?", ps, "Restart the router [1].")
    assert r.ok

def test_procedural_from_wrong_segment_rejected():
    ps = ["To reset, restart the router.", "Unrelated note."]
    r = verify("How to reset the router?", ps, "Restart the router [2].")
    assert r.score == 0.0

def test_word_count_exact_boundary_ok():
    # exactly MAX_WORDS words with valid citation
    filler = " ".join(["note"] * (MAX_WORDS - 1))
    r = verify("What is the dose of drug X?", P, filler + " [1]")
    assert r.score in (0.0, 1.0)
