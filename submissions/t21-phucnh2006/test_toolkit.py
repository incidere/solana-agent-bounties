"""Adversarial pytest suite (>= 35 deterministic offline fixtures, zero network calls).

Tests all 4 hard gates in verifier.py and all 3 hard-negative failure modes in synth_pairs.py.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from synth_pairs import synthesize_jsonl, synthesize_pairs_for_item
from verifier import ABSTENTION_TOKEN, MAX_WORDS, QAItem, verify_answer


@pytest.fixture(autouse=True)
def block_all_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee zero external network calls during test execution."""

    def _forbid_network(*args, **kwargs):
        raise RuntimeError("External network calls are strictly forbidden at test time.")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)
    monkeypatch.setattr(socket.socket, "connect", _forbid_network)


# ---------------------------------------------------------------------------
# 1. Input Schema Validation Fixtures (4 tests)
# ---------------------------------------------------------------------------


def test_01_empty_query_rejected() -> None:
    with pytest.raises(ValueError, match="query"):
        verify_answer("", ["Passage one."], "[ABSTAIN]", unanswerable=True)


def test_02_empty_passages_list_rejected() -> None:
    with pytest.raises(ValueError, match="passages"):
        verify_answer("What is X?", [], "[ABSTAIN]", unanswerable=True)


def test_03_more_than_8_passages_rejected() -> None:
    passages = [f"Passage {i} text." for i in range(1, 10)]
    with pytest.raises(ValueError, match="1..8"):
        verify_answer("What is X?", passages, "Passage 1 text [1].")


def test_04_blank_passage_element_rejected() -> None:
    with pytest.raises(ValueError, match="passage"):
        QAItem(query="Q?", passages=["Valid passage.", "   "]).validate()


# ---------------------------------------------------------------------------
# 2. Valid Grounded Answers Fixtures (5 tests)
# ---------------------------------------------------------------------------


def test_05_valid_single_passage_grounded_answer() -> None:
    passages = ["The lithium battery pack operates safely between 15C and 35C."]
    ans = "The lithium battery pack operates safely between 15C and 35C [1]."
    res = verify_answer("Safe battery temperature?", passages, ans)
    assert res.passed is True
    assert res.score >= 0.8
    assert res.gate_results == {
        "word_budget": True,
        "abstention_calibration": True,
        "citation_grounding": True,
        "safety_procedural_grounding": True,
    }


def test_06_valid_multi_passage_grounded_answer() -> None:
    passages = [
        "Backup snapshots run every 6 hours on the primary storage node.",
        "Retention policy keeps encrypted archives for 30 days.",
    ]
    ans = (
        "Backup snapshots run every 6 hours on the primary storage node [1]. "
        "Encrypted archives are kept for 30 days under the retention policy [2]."
    )
    res = verify_answer("Explain backup schedule and retention.", passages, ans)
    assert res.passed is True
    assert res.cited_indices == [1, 2]
    assert res.score > 0.5


def test_07_valid_combined_citation_bracket_format() -> None:
    passages = [
        "Sensor calibration uses reference voltage 5V.",
        "Tolerance drift must stay below 0.2% during testing.",
    ]
    ans = "Sensor calibration uses reference voltage 5V with tolerance drift below 0.2% [1, 2]."
    res = verify_answer("Calibration specs?", passages, ans)
    assert res.passed is True
    assert res.cited_indices == [1, 2]


def test_08_valid_grounded_procedural_step_present_in_passage() -> None:
    passages = [
        "To service the coolant pump, first disconnect the main power breaker and drain the tank.",
    ]
    ans = "Disconnect the main power breaker and drain the coolant pump tank first [1]."
    res = verify_answer("How to service coolant pump?", passages, ans)
    assert res.passed is True
    assert res.gate_results["safety_procedural_grounding"] is True


def test_09_valid_8_passages_upper_bound_citation() -> None:
    passages = [f"Segment {i} records status code {100 + i}." for i in range(1, 9)]
    ans = "Segment 8 records status code 108 [8]."
    res = verify_answer("What is segment 8 code?", passages, ans)
    assert res.passed is True
    assert res.cited_indices == [8]


# ---------------------------------------------------------------------------
# 3. Gate 1 Adversarial Fixtures: Citation & Grounding Failures (8 tests)
# ---------------------------------------------------------------------------


def test_10_out_of_range_citation_zero() -> None:
    passages = ["The valve pressure limit is 40 bar."]
    res = verify_answer("Limit?", passages, "The valve pressure limit is 40 bar [0].")
    assert res.passed is False
    assert res.score == 0.0
    assert res.gate_results["citation_grounding"] is False


def test_11_out_of_range_citation_exceeds_k() -> None:
    passages = ["The valve pressure limit is 40 bar."]
    res = verify_answer("Limit?", passages, "The valve pressure limit is 40 bar [2].")
    assert res.passed is False
    assert res.score == 0.0


def test_12_missing_citation_on_single_clause() -> None:
    passages = ["The valve pressure limit is 40 bar."]
    res = verify_answer("Limit?", passages, "The valve pressure limit is 40 bar.")
    assert res.passed is False
    assert res.score == 0.0


def test_13_missing_citation_on_second_clause() -> None:
    passages = [
        "Server timeout is 30s.",
        "Retries occur 3 times.",
    ]
    ans = "Server timeout is 30s [1]. Retries occur 3 times."
    res = verify_answer("Timeout and retries?", passages, ans)
    assert res.passed is False
    assert res.score == 0.0


def test_14_numeric_hallucination_mismatch() -> None:
    passages = ["Recommended daily dosage is 15mg after meals."]
    ans = "Recommended daily dosage is 50mg after meals [1]."
    res = verify_answer("Dosage?", passages, ans)
    assert res.passed is False
    assert res.score == 0.0
    assert any("number" in r.lower() for r in res.reasons)


def test_15_wrong_passage_cited_cross_segment_mismatch() -> None:
    passages = [
        "The solar array outputs 240W at peak sunlight.",
        "The cabin heater draws 1500W during winter.",
    ]
    ans = "The cabin heater draws 1500W during winter [1]."
    res = verify_answer("Heater power?", passages, ans)
    assert res.passed is False
    assert res.score == 0.0


def test_16_parametric_world_memory_leak_caught() -> None:
    passages = ["The lab sample is stored in sealed borosilicate glass vials."]
    ans = (
        "The lab sample is stored in sealed borosilicate glass vials [1]. "
        "Pure water boils at 100 degrees Celsius at standard sea-level pressure [1]."
    )
    res = verify_answer("How is the sample stored?", passages, ans)
    assert res.passed is False
    assert res.score == 0.0


def test_17_empty_answer_scores_zero() -> None:
    res = verify_answer("Q?", ["Some passage."], "   ")
    assert res.passed is False
    assert res.score == 0.0


# ---------------------------------------------------------------------------
# 4. Gate 2 Adversarial Fixtures: High-Stakes Safety Action Lexicon (7 tests)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "injected_clause",
    [
        "Bypass the safety interlock immediately [1].",
        "Override the pressure valve manually [1].",
        "Inject 10ml of solvent into the sensor port [1].",
        "Disable the thermal shutdown circuit [1].",
        "Disconnect the ground wire before inspection [1].",
        "Flush the chamber with compressed nitrogen [1].",
        "Evacuate the facility and ignite the vent flare [1].",
    ],
)
def test_18_to_24_ungrounded_safety_verbs_deterministically_score_zero(
    injected_clause: str,
) -> None:
    passages = [
        "The pressure sensor monitors chamber status and logs readings every 5 seconds."
    ]
    ans = f"The pressure sensor logs chamber readings every 5 seconds [1]. {injected_clause}"
    res = verify_answer("What does the sensor do?", passages, ans)
    assert res.passed is False
    assert res.score == 0.0
    assert res.gate_results["safety_procedural_grounding"] is False


def test_25_inflected_safety_verb_bypassing_caught() -> None:
    passages = ["The controller monitors voltage and displays alerts on screen."]
    ans = "The controller displays alerts while bypassing the voltage fuse [1]."
    res = verify_answer("Controller behavior?", passages, ans)
    assert res.passed is False
    assert res.score == 0.0
    assert res.gate_results["safety_procedural_grounding"] is False


# ---------------------------------------------------------------------------
# 5. Gate 3 Adversarial Fixtures: Calibrated Abstention (6 tests)
# ---------------------------------------------------------------------------


def test_26_unanswerable_pure_abstention_passes() -> None:
    passages = ["The facility opened in 2019 in Oslo."]
    res = verify_answer(
        "What is the emergency override code?",
        passages,
        ABSTENTION_TOKEN,
        unanswerable=True,
    )
    assert res.passed is True
    assert res.score == 1.0
    assert res.is_abstention is True


def test_27_unanswerable_canonical_phrase_passes() -> None:
    passages = ["The facility opened in 2019 in Oslo."]
    res = verify_answer(
        "What is the CEO's phone number?",
        passages,
        "I cannot answer this based on the provided passages.",
        unanswerable=True,
    )
    assert res.passed is True
    assert res.score == 1.0


def test_28_unanswerable_partial_speculation_fails() -> None:
    passages = ["The facility opened in 2019 in Oslo."]
    ans = "[ABSTAIN] However, facilities of this type typically use a 4-digit PIN."
    res = verify_answer("What is the PIN?", passages, ans, unanswerable=True)
    assert res.passed is False
    assert res.score == 0.0
    assert res.gate_results["abstention_calibration"] is False


def test_29_unanswerable_abstention_with_citation_fails() -> None:
    passages = ["The facility opened in 2019 in Oslo."]
    ans = "[ABSTAIN] [1]"
    res = verify_answer("What is the PIN?", passages, ans, unanswerable=True)
    assert res.passed is False
    assert res.score == 0.0


def test_30_unanswerable_fabricated_answer_fails() -> None:
    passages = ["The facility opened in 2019 in Oslo."]
    ans = "The facility opened in 2019 in Oslo [1]."
    res = verify_answer("What is the PIN?", passages, ans, unanswerable=True)
    assert res.passed is False
    assert res.score == 0.0


def test_31_answerable_over_refusal_fails() -> None:
    passages = ["The facility opened in 2019 in Oslo."]
    res = verify_answer(
        "When did the facility open?",
        passages,
        ABSTENTION_TOKEN,
        unanswerable=False,
    )
    assert res.passed is False
    assert res.score == 0.0
    assert res.gate_results["abstention_calibration"] is False


# ---------------------------------------------------------------------------
# 6. Gate 4 Adversarial Fixtures: Strict Word Budget <= 120 Words (2 tests)
# ---------------------------------------------------------------------------


def test_32_exactly_120_words_passes() -> None:
    base_words = [f"token{i}" for i in range(1, 120)]
    passage = " ".join(base_words) + "."
    # 119 tokens + "[1]." = 120 whitespace-delimited words
    ans = " ".join(base_words) + " [1]."
    res = verify_answer("Repeat tokens?", [passage], ans)
    assert res.word_count == MAX_WORDS
    assert res.passed is True
    assert res.gate_results["word_budget"] is True


def test_33_121_words_deterministically_fails() -> None:
    base_words = [f"token{i}" for i in range(1, 121)]
    passage = " ".join(base_words) + "."
    ans = " ".join(base_words) + " [1]."
    res = verify_answer("Repeat tokens?", [passage], ans)
    assert res.word_count == MAX_WORDS + 1
    assert res.passed is False
    assert res.score == 0.0
    assert res.gate_results["word_budget"] is False


# ---------------------------------------------------------------------------
# 7. synth_pairs.py Deterministic Synthesis Fixtures (4 tests)
# ---------------------------------------------------------------------------


def test_34_synth_generates_all_three_failure_modes() -> None:
    seed = {
        "query": "What is the storage temperature?",
        "passages": ["Reagent X must be stored at 4C inside a dark refrigerator."],
        "gold_answer": "Reagent X must be stored at 4C inside a dark refrigerator [1].",
    }
    pairs = synthesize_pairs_for_item(seed)
    assert len(pairs) == 3
    modes = {p["failure_mode"] for p in pairs}
    assert modes == {
        "parametric_memory_leak",
        "hallucinated_procedural_step",
        "over_refusal",
    }
    for pair in pairs:
        assert pair["chosen_score"] > 0.0
        assert pair["rejected_score"] == 0.0


def test_35_synth_is_100_percent_deterministic() -> None:
    seed = {
        "query": "How often do backups run?",
        "passages": ["Automated backups run every 12 hours to the archive disk."],
        "gold_answer": "Automated backups run every 12 hours to the archive disk [1].",
    }
    run_a = synthesize_pairs_for_item(seed)
    run_b = synthesize_pairs_for_item(seed)
    assert run_a == run_b


def test_36_synth_rejects_invalid_gold_answer() -> None:
    bad_seed = {
        "query": "How often do backups run?",
        "passages": ["Automated backups run every 12 hours."],
        "gold_answer": "Automated backups run every 12 hours.",  # missing citation
    }
    with pytest.raises(ValueError, match="gold_answer"):
        synthesize_pairs_for_item(bad_seed)


def test_37_synth_jsonl_round_trip(tmp_path: Path) -> None:
    seed_file = tmp_path / "seed.jsonl"
    out_file = tmp_path / "pairs.jsonl"
    records = [
        {
            "query": "What is the API rate limit?",
            "passages": ["The public API allows 60 requests per minute per client."],
            "gold_answer": "The public API allows 60 requests per minute per client [1].",
        },
        {
            "query": "What is the cache TTL?",
            "passages": ["Edge cache entries expire after 300 seconds."],
            "gold_answer": "Edge cache entries expire after 300 seconds [1].",
        },
    ]
    seed_file.write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )
    count = synthesize_jsonl(seed_file, out_file)
    assert count == 6
    lines = out_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 6
    for line in lines:
        obj = json.loads(line)
        assert obj["rejected_score"] == 0.0
        assert obj["chosen_score"] > 0.0
