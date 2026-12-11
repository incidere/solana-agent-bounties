"""synth_traces.py
Deterministic synthetic benchmark generator & N x N cross-profile swap matrix evaluator (t=23).
"""

from __future__ import annotations

import random
from typing import Dict, List

from kinematics_auth import KinematicsVerifier, Profile, TraceTick


def _stable_style_offset(style: str) -> int:
    return sum((idx + 1) * ord(ch) for idx, ch in enumerate(style))


def generate_synthetic_session(
    style: str,
    condition: str,
    seed: int,
) -> List[TraceTick]:
    """Generate deterministic traces for >= 2 styles across all 4 conditions:
    - enrolled_normal: baseline velocity & burst rhythm
    - enrolled_fatigued: slightly slower velocity & moderate jitter (genuine)
    - stranger: different user dynamics & channel mix (impostor)
    - habit_mimic: matches velocity/channels but has robotic/bimodal burst-rhythm flaw (impostor)
    """
    rng = random.Random(seed)
    ticks: List[TraceTick] = []

    if style == "Desktop-Workstation":
        base_dt = 45.0
        dt_jitter = 12.0
        step_mean, step_std = 0.012, 0.004
        channel_weights = {"DIRECT_KEY": 0.65, "VIRTUAL_GRID": 0.25, "BATCH_INSERT": 0.10}
    else:  # Mobile-Kiosk
        base_dt = 130.0
        dt_jitter = 32.0
        step_mean, step_std = 0.028, 0.009
        channel_weights = {"DIRECT_KEY": 0.10, "VIRTUAL_GRID": 0.35, "BATCH_INSERT": 0.55}

    if condition == "enrolled_fatigued":
        base_dt *= 1.15
        dt_jitter *= 1.20
        step_mean *= 0.92
    elif condition == "stranger":
        base_dt = 260.0 if style == "Desktop-Workstation" else 28.0
        dt_jitter = 95.0
        step_mean *= 2.4
        channel_weights = {"DIRECT_KEY": 0.20, "VIRTUAL_GRID": 0.20, "BATCH_INSERT": 0.60}

    current_ts = 1000
    curr_x = rng.uniform(0.1, 0.5)
    curr_y = rng.uniform(0.1, 0.5)
    num_ticks = rng.randint(48, 62)

    channels = list(channel_weights.keys())
    weights = list(channel_weights.values())

    for i in range(num_ticks):
        if condition == "habit_mimic":
            # Matches average velocity/channels, but exhibits unnatural burst-rhythm alternation
            dt = 6 if (i % 4 != 0) else int(base_dt * 3.8)
        else:
            dt = max(5, int(rng.gauss(base_dt, dt_jitter)))
        current_ts += dt

        dx = rng.gauss(step_mean, step_std)
        dy = rng.gauss(step_mean, step_std)
        curr_x = max(0.0, min(1.0, curr_x + dx))
        curr_y = max(0.0, min(1.0, curr_y + dy))

        act_kind = rng.choices(channels, weights=weights, k=1)[0]
        ticks.append(TraceTick(current_ts, curr_x, curr_y, act_kind))

    return ticks


def run_benchmark() -> Dict[str, float]:
    styles = ["Desktop-Workstation", "Mobile-Kiosk"]
    conditions = ["enrolled_normal", "enrolled_fatigued", "stranger", "habit_mimic"]

    profiles: Dict[str, Profile] = {}
    for style in styles:
        offset = _stable_style_offset(style)
        training_sessions = [
            generate_synthetic_session(style, "enrolled_normal", seed=100 + offset + i)
            for i in range(15)
        ]
        profiles[style] = KinematicsVerifier.calibrate_profile(style, training_sessions)

    test_suite: Dict[str, Dict[str, List[List[TraceTick]]]] = {}
    for style in styles:
        offset = _stable_style_offset(style)
        test_suite[style] = {}
        for c_idx, cond in enumerate(conditions):
            test_suite[style][cond] = [
                generate_synthetic_session(
                    style, cond, seed=5000 + offset + c_idx * 100 + i * 7
                )
                for i in range(25)
            ]

    total_accepted_legit = 0
    total_legit = 0
    total_false_accept = 0
    total_impostors = 0

    for target_name, profile in profiles.items():
        print(f"\n--- Target Profile: {target_name} (max_z={profile.thresholds['max_z_distance']:.3f}) ---")
        for eval_style in styles:
            for cond in conditions:
                sessions = test_suite[eval_style][cond]
                passed_count = sum(
                    1 for s in sessions if KinematicsVerifier.verify_session(profile, s)[0]
                )
                rate = passed_count / len(sessions)
                is_genuine = target_name == eval_style and cond in (
                    "enrolled_normal",
                    "enrolled_fatigued",
                )
                if is_genuine:
                    total_legit += len(sessions)
                    total_accepted_legit += passed_count
                else:
                    total_impostors += len(sessions)
                    total_false_accept += passed_count
                print(
                    f"  Eval [{eval_style:<20}] | Cond [{cond:<17}] -> Accept: {rate * 100:5.1f}%"
                )

    frr = (total_legit - total_accepted_legit) / max(total_legit, 1)
    far = total_false_accept / max(total_impostors, 1)
    print(f"\nFRR: {frr * 100:.2f}% | FAR: {far * 100:.2f}%")
    return {"frr": frr, "far": far, "total_legit": float(total_legit), "total_impostors": float(total_impostors)}


if __name__ == "__main__":
    run_benchmark()
