"""Tests for 2D kinematics & burst-rhythm anomaly verifier (t=23)."""
from kinematics_auth import KinematicsAuthenticator
from synth_traces import generate_session, run_benchmark


def test_cross_profile_swap_matrix_and_far_frr():
    report = run_benchmark()
    assert report["FAR"] == 0.0
    assert report["FRR"] == 0.0


def test_profile_a_never_unlocks_on_b():
    auth = KinematicsAuthenticator(threshold=0.35)
    auth.enroll("A", [generate_session("rapid_direct", "enrolled_normal", i) for i in range(4)])
    auth.enroll("B", [generate_session("slow_batch", "enrolled_normal", i) for i in range(4)])
    assert auth.verify("A", generate_session("slow_batch", "enrolled_normal", 50)) is False
    assert auth.verify("B", generate_session("rapid_direct", "enrolled_normal", 50)) is False
