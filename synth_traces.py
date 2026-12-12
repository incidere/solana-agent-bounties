"""Synthetic multi-channel trajectory & burst benchmark generator (t=23)."""
from __future__ import annotations

import random
from kinematics_auth import Tick, KinematicsAuthenticator


def generate_session(style: str, variant: str, seed: int) -> list[Tick]:
    """
    Generate synthetic sessions for >=2 styles ('rapid_direct', 'slow_batch')
    and variants ('enrolled_normal', 'enrolled_fatigued', 'stranger', 'habit_mimic').
    """
    rng = random.Random(seed)
    ticks: list[Tick] = []
    t = 0.0
    x, y = 0.1, 0.1

    if style == "rapid_direct":
        base_dt = 35.0 if variant != "enrolled_fatigued" else 42.0
        step_x, step_y = 0.03, 0.015
        channel = "DIRECT_KEY"
        sym = 1
    else:  # slow_batch
        base_dt = 180.0 if variant != "enrolled_fatigued" else 210.0
        step_x, step_y = 0.01, 0.04
        channel = "BATCH_INSERT"
        sym = 4

    if variant == "stranger":
        base_dt *= 2.8
        step_x, step_y = -0.05, 0.05
    elif variant == "habit_mimic":
        base_dt *= 1.6
        step_x, step_y = 0.06, -0.02

    n = 16
    for i in range(n):
        t += max(5.0, base_dt + rng.uniform(-4.0, 4.0))
        jitter = 0.002 if variant in ("enrolled_normal", "enrolled_fatigued") else 0.04
        x = max(0.0, min(1.0, x + step_x + rng.uniform(-jitter, jitter)))
        y = max(0.0, min(1.0, y + step_y + rng.uniform(-jitter, jitter)))
        act = "EDIT" if (variant == "stranger" and i % 3 == 0) else ("KEY" if i % 2 else "MOVE")
        ticks.append(Tick(ts_ms=t, x_norm=x, y_norm=y, act_kind=act, channel=channel, symbol_count=sym))
    return ticks


def run_benchmark() -> dict:
    auth = KinematicsAuthenticator(threshold=0.35)
    styles = ("rapid_direct", "slow_batch")
    for s in styles:
        enroll_sessions = [generate_session(s, "enrolled_normal", seed=100 + i) for i in range(5)]
        auth.enroll(s, enroll_sessions)

    # N x N cross-profile swap matrix + FAR/FRR
    false_rejects = 0
    total_genuine = 0
    false_accepts = 0
    total_impostor = 0

    for target in styles:
        for v in ("enrolled_normal", "enrolled_fatigued"):
            total_genuine += 1
            if not auth.verify(target, generate_session(target, v, seed=999)):
                false_rejects += 1
        for other in styles:
            if other != target:
                total_impostor += 1
                if auth.verify(target, generate_session(other, "enrolled_normal", seed=888)):
                    false_accepts += 1
        for imp in ("stranger", "habit_mimic"):
            total_impostor += 1
            if auth.verify(target, generate_session(target, imp, seed=777)):
                false_accepts += 1

    return {
        "FAR": false_accepts / total_impostor,
        "FRR": false_rejects / total_genuine,
        "total_genuine": total_genuine,
        "total_impostor": total_impostor,
    }


if __name__ == "__main__":
    print(run_benchmark())
