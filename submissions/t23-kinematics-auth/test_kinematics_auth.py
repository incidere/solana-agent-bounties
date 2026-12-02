import unittest

from kinematics_auth import enroll_profile, verify_session_sequential
from synth_traces import STYLES, generate_session, run_benchmark


class TestKinematicsAuth(unittest.TestCase):
    def test_full_benchmark_far_frr_and_swap_matrix(self) -> None:
        report = run_benchmark()
        self.assertLessEqual(report["summary"]["FAR"], 0.05)
        self.assertLessEqual(report["summary"]["FRR"], 0.10)
        matrix = report["swap_matrix_accept_rate"]
        for a in STYLES:
            for b in STYLES:
                rate = matrix[a.profile_id][b.profile_id]
                if a.profile_id == b.profile_id:
                    self.assertGreaterEqual(rate, 0.90)
                else:
                    self.assertEqual(rate, 0.0, f"Cross-profile unlock {a.profile_id} -> {b.profile_id}: {rate}")

    def test_hardware_polling_rate_invariance(self) -> None:
        spec = STYLES[0]
        enroll_sessions = [
            generate_session(spec, f"en_{k}", seed=100 + k, poll_rate_mult=1.0)
            for k in range(8)
        ]
        model = enroll_profile(spec.profile_id, enroll_sessions)
        # Verify at 2x higher polling rate and 0.5x lower polling rate
        high_rate = generate_session(spec, "hi_rate", seed=777, poll_rate_mult=2.0)
        low_rate = generate_session(spec, "lo_rate", seed=778, poll_rate_mult=0.5)
        self.assertTrue(verify_session_sequential(model, high_rate).accept)
        self.assertTrue(verify_session_sequential(model, low_rate).accept)

    def test_enrollment_requires_minimum_sessions(self) -> None:
        spec = STYLES[1]
        with self.assertRaises(ValueError):
            enroll_profile(spec.profile_id, [generate_session(spec, "only1", seed=1)])


if __name__ == "__main__":
    unittest.main()
