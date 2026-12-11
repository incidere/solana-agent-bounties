"""Pytest verification suite for t=23 Multi-Channel 2D Kinematics & Burst-Rhythm Anomaly Verifier."""

from __future__ import annotations

import socket

import pytest

from kinematics_auth import KinematicsVerifier, TraceTick
from synth_traces import generate_synthetic_session, run_benchmark


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _deny(*args, **kwargs):
        raise RuntimeError("Zero external network calls allowed at test time.")

    monkeypatch.setattr(socket, "create_connection", _deny)


def test_feature_extraction_length_and_determinism() -> None:
    sess = generate_synthetic_session("Desktop-Workstation", "enrolled_normal", seed=42)
    f1 = KinematicsVerifier.extract_features(sess)
    f2 = KinematicsVerifier.extract_features(sess)
    assert len(f1) == 14
    assert f1 == f2


def test_short_trace_handled_safely() -> None:
    assert KinematicsVerifier.extract_features([]) == [0.0] * 14
    assert KinematicsVerifier.extract_features([TraceTick(0, 0.1, 0.2, "DIRECT_KEY")]) == [0.0] * 14


def test_benchmark_low_far_and_frr_and_deterministic() -> None:
    res1 = run_benchmark()
    res2 = run_benchmark()
    assert res1 == res2
    assert res1["frr"] <= 0.15
    assert res1["far"] <= 0.05
