import pytest
from verifier import score
from synth_pairs import pairs

Q = "When does intake close?"
P = ["Intake does close at noon.", "Keep the monitor connected."]
G = "Intake does close at noon [1]."


@pytest.mark.parametrize("answer", [
    "", " ", "ABSTAIN", "ABSTAIN [1]", "Probably noon", "Noon [1]",
    "Intake does close at noon", "Intake does close at noon []",
    "Intake does close at noon [0]", "Intake does close at noon [-1]",
    "Intake does close at noon [3]", "Intake does close at noon [01]",
    "Intake does close at noon [1.0]", "Intake does close at noon [10]",
    "Intake does close at noon [1][2]", "Intake does close at noon [2]",
    "Intake does not close at noon [1]", "Intake does close at midnight [1]",
    G + " Disconnect the monitor.", G + " Restart the monitor [2].",
    G + " Maybe.", "Do close intake at noon [1]", G + " ABSTAIN",
    "Intake does close at noon and on Sundays [1]", "Intake does close before noon [1]",
    "Tokyo is in Japan [1].", "Keep the monitor connected [2].",
    G + " [1]", G + " []", "[1]", G * 40, None,
])
def test_reject(answer):
    assert score(Q, P, answer) == 0


def test_abstention():
    assert score("Which warehouse closed?", P, "ABSTAIN") == 1
    assert score("Which warehouse closed?", P, G) == 0


def test_exact_copy_preserves_prohibition():
    assert score("disconnect monitor?", ["Do not disconnect the monitor."], "Disconnect the monitor [1].") == 0


@pytest.mark.parametrize("n,expected", [(120, 1), (121, 0)])
def test_budget(n, expected):
    text = " ".join(["intake"] * n)
    assert score("intake?", [text], text + " [1].") == expected


def test_two_claims():
    assert score("intake?", ["Intake opens Monday. Intake closes Friday."],
                 "Intake opens Monday [1]. Intake closes Friday [1].") == 1


def test_pairs():
    seed = dict(query=Q, passages=P, gold_answer=G)
    rows = list(pairs(seed))
    assert rows == list(pairs(seed))
    assert len({r["failure"] for r in rows}) == 3
    assert all(score(Q, P, r["chosen"]) == 1 and score(Q, P, r["rejected"]) == 0 for r in rows)
