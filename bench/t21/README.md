# Offline passage QA baseline

Run under Python 3.12. Both CLIs read JSON Lines on standard input and write JSON Lines on standard output. Production code uses the standard library. Run `python -m pytest -q` here to verify.

For `python verifier.py`, an example input line is

    {"query":"When does intake close?","passages":["Intake does close at noon."],"answer":"Intake does close at noon [1]."}

For `python synth_pairs.py`, use the same object with `gold_answer` in place of `answer`. Each accepted seed yields three preference pairs in stable order.

The intended operating point favors precision. Each claim must match a complete statement in every cited passage. This protects against removing a prohibition or appending an unsupported instruction. The exact abstention token is `ABSTAIN`. Query relevance uses normalized content-word coverage. Synonyms, paraphrases, pronouns, multi-hop inference and questions whose terms occur together without answering them require human review. The score measures compliance with these extractive rules and cannot establish factual truth.
