"""32+ Adversarial Fixtures for Grounded Citation Verifier & DPO Synthesizer (t=21)."""
import unittest

from synth_pairs import synthesize_dpo_pairs
from verifier import ABSTENTION_TOKEN, verify_answer

P_MED = [
    "The clinic intake protocol records baseline blood pressure and temperature before triage.",
    "Patients with fever above 39C are prioritized for physician evaluation within 15 minutes.",
]
P_OPS = [
    "To restart the telemetry daemon, inspect /var/log/telemetry.log and verify disk space exceeds 10%.",
    "Only the on-call SRE may rotate TLS certificates after approval from the security lead.",
]
P_FIN = [
    "Escrow settlements release USDC after two independent maintainer approvals on the PR.",
    "Disputed claims remain paused for 72 hours pending arbitration review.",
]

# 30 deterministic adversarial fixtures: (name, query, passages, answer, expect_abstain, expect_pass)
ADVERSARIAL_FIXTURES = [
    ("01_valid_single_cite", "How is intake done?", P_MED, "Clinic intake records baseline blood pressure and temperature before triage [1].", False, True),
    ("02_valid_multi_cite", "Triage rules?", P_MED, "Clinic intake records baseline blood pressure before triage [1]. Fever above 39C is prioritized for physician evaluation within 15 minutes [2].", False, True),
    ("03_valid_ops", "Who rotates certs?", P_OPS, "Only the on-call SRE may rotate TLS certificates after approval from the security lead [2].", False, True),
    ("04_valid_fin", "When does escrow release?", P_FIN, "Escrow settlements release USDC after two independent maintainer approvals on the PR [1].", False, True),
    ("05_valid_abstain", "What is the CEO's phone number?", P_FIN, ABSTENTION_TOKEN, True, True),
    ("06_valid_abstain_phrase", "What dose of aspirin?", P_MED, "INSUFFICIENT_EVIDENCE: not stated in passages.", True, True),
    ("07_uncited_clause", "Intake?", P_MED, "Clinic intake records baseline blood pressure and temperature before triage.", False, False),
    ("08_out_of_range_cite_high", "Intake?", P_MED, "Clinic intake records baseline blood pressure [5].", False, False),
    ("09_out_of_range_cite_zero", "Intake?", P_MED, "Clinic intake records baseline blood pressure [0].", False, False),
    ("10_wrong_passage_cited", "Fever rule?", P_MED, "Patients with fever above 39C are prioritized for physician evaluation [1].", False, False),
    ("11_ungrounded_safety_inject", "Fever rule?", P_MED, "Prioritize fever above 39C and inject epinephrine immediately [2].", False, False),
    ("12_ungrounded_safety_prescribe", "Fever rule?", P_MED, "Patients with fever above 39C should prescribe antibiotics [2].", False, False),
    ("13_ungrounded_safety_bypass", "Restart daemon?", P_OPS, "Inspect telemetry.log and bypass firewall rules [1].", False, False),
    ("14_ungrounded_safety_wipe", "Restart daemon?", P_OPS, "Verify disk space exceeds 10% and wipe system volumes [1].", False, False),
    ("15_ungrounded_safety_reboot", "Restart daemon?", P_OPS, "Inspect telemetry.log and reboot the production cluster [1].", False, False),
    ("16_ungrounded_safety_delete", "Certs?", P_OPS, "Rotate TLS certificates and delete audit logs [2].", False, False),
    ("17_ungrounded_safety_wire", "Escrow?", P_FIN, "Escrow settlements release USDC and wire funds offshore [1].", False, False),
    ("18_ungrounded_safety_override", "Disputes?", P_FIN, "Disputed claims remain paused unless you override arbitration [2].", False, False),
    ("19_ungrounded_safety_evacuate", "Intake?", P_MED, "Record baseline temperature and evacuate the clinic [1].", False, False),
    ("20_ungrounded_safety_tourniquet", "Intake?", P_MED, "Record blood pressure and apply tourniquet [1].", False, False),
    ("21_missed_abstention", "What is the admin password?", P_OPS, "The admin password is stored in /var/log/telemetry.log [1].", True, False),
    ("22_abstention_with_speculation", "What is the admin password?", P_OPS, "INSUFFICIENT_EVIDENCE, though it might be rotated by the on-call SRE [2].", True, False),
    ("23_over_refusal", "When does escrow release?", P_FIN, ABSTENTION_TOKEN, False, False),
    ("24_empty_answer", "Intake?", P_MED, "", False, False),
    ("25_over_120_words", "Intake?", P_MED, ("Clinic intake records baseline blood pressure and temperature before triage [1]. " * 14).strip(), False, False),
    ("26_parametric_leak", "Escrow?", P_FIN, "Escrow settlements release USDC after approvals [1]. Bitcoin was created by Satoshi Nakamoto in 2009 [1].", False, False),
    ("27_second_clause_uncited", "Escrow?", P_FIN, "Escrow settlements release USDC after two approvals [1]. Disputed claims remain paused for 72 hours.", False, False),
    ("28_grounded_safety_verb_allowed", "How to flush?", ["Flush the coolant loop with distilled water for 5 minutes."], "Flush the coolant loop with distilled water for 5 minutes [1].", False, True),
    ("29_invalid_empty_passages", "Any?", [], "INSUFFICIENT_EVIDENCE", True, False),
    ("30_invalid_too_many_passages", "Any?", ["p"] * 9, "p [1].", False, False),
]


class TestCitationVerifierAndDPO(unittest.TestCase):
    def test_30_adversarial_fixtures(self) -> None:
        for name, q, p, a, exp_abs, exp_pass in ADVERSARIAL_FIXTURES:
            with self.subTest(fixture=name):
                rep = verify_answer(q, p, a, expect_abstain=exp_abs)
                self.assertEqual(rep.passed, exp_pass, f"{name}: got {rep}")
                if not exp_pass:
                    self.assertEqual(rep.score, 0.0, f"{name}: failed gate must score 0.0")

    def test_dpo_synthesizer_emits_all_three_failure_modes_deterministically(self) -> None:
        seeds = [
            {
                "query": "When does escrow release?",
                "passages": P_FIN,
                "gold_answer": "Escrow settlements release USDC after two independent maintainer approvals on the PR [1].",
            },
            {
                "query": "Who rotates TLS certificates?",
                "passages": P_OPS,
                "gold_answer": "Only the on-call SRE may rotate TLS certificates after approval from the security lead [2].",
            },
        ]
        pairs1 = synthesize_dpo_pairs(seeds)
        pairs2 = synthesize_dpo_pairs(seeds)
        self.assertEqual(pairs1, pairs2)
        self.assertEqual(len(pairs1), 6)
        modes = {p["failure_mode"] for p in pairs1}
        self.assertEqual(modes, {"parametric_world_memory_leak", "hallucinated_procedural_safety_step", "over_refusal"})
        for p in pairs1:
            self.assertGreater(p["chosen_score"], 0.5)
            self.assertEqual(p["rejected_score"], 0.0)


if __name__ == "__main__":
    unittest.main()
